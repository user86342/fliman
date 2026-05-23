import os
import io
from pathlib import Path
import py7zr
import shutil
from zipfile import ZipFile, ZIP_DEFLATED
import sqlite3
import http.server
import socketserver
import threading
import webbrowser
import urllib.parse
import re
from anyascii import anyascii
import xml.etree.ElementTree as ET
from PIL import Image
import pillow_jxl
import base64
import time

# Install prerequisites:
# pip install pillow pillow-jxl-plugin
# pip install anyascii
# pip install py7zr


# Configuration:

# flidir_cfg : path to the library (where .inpx file is).
flidir_cfg = r""

# (optional) catfile_cfg : name of the library catalog file. '$' means the file name is the same as directory name
catfile_cfg = r"$"

# (optional) workdir_cfg : directory, where temporary files will be saved to.
workdir_cfg = r"."

# http server host address and port. Default is localhost
PORT = 8000
HOST = ""


HTML_FILE = "index.html"
FULL_DB_PATH = None

def slugify_any(text: str) -> str:
    ascii_text = anyascii(text)
    slug = ascii_text.lower()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)
    slug = re.sub(r'[\s-]+', '-', slug)
    return slug.strip('-')


def lib_get_filename(db_cursor, book_id):
    print(f"Resolving download file path for book ID: {book_id}")
    db_cursor.execute(f"SELECT LOCATION_COL, AUTHOR_COL, TITLE_COL, FILE_COL, EXT_COL FROM tb_catalog WHERE id={book_id} LIMIT 1;")
    row = db_cursor.fetchone()
    print(' / '.join(row))
    file_loc = row[0]
    title = row[2]
    file_ext = row[4]
    file_name_raw = row[3] + '.' + file_ext
    file_name_base = row[3]
    cache_path = os.path.join(workdir_cfg, "cache", book_id)
    Path(cache_path).mkdir(parents=True, exist_ok=True)
    authors = row[1].split(':')
    author_short = ""
    for aitem in authors:
        author_short += aitem.replace(',','-') + '-'
        if len(author_short) > 30:
            break
    filename = slugify_any(author_short.rstrip('-')) + '_' + slugify_any(title[:30]) + '.' + file_ext
    if os.path.isfile(os.path.join(cache_path, filename)):
        return os.path.join(cache_path, filename)
    
    with py7zr.SevenZipFile(os.path.join(flidir_cfg, file_loc) + '.7z', mode='r') as archive:
        archive.extract(targets=[file_name_raw], path=cache_path)
        
    print(f"Extract {file_name_raw} from {os.path.join(flidir_cfg, file_loc) + '.7z'} to {cache_path}")
    
    fb2tree = ET.parse(os.path.join(cache_path, file_name_raw))
    fb2root = fb2tree.getroot()
    namespace = 'http://www.gribuser.ru/xml/fictionbook/2.0'
    ET.register_namespace("", namespace)
    ET.register_namespace("l", "http://www.w3.org/1999/xlink")

    elements = fb2root.findall('.//{%s}image' % namespace)
    
    cover = None
    images = []

    for element in elements:
        for key, value in element.attrib.items():
            item = value.lstrip('#')
            if item == 'cover':
                cover = item
            else:
                images.append(item)
    
    if cover is not None or len(images) > 0:
        imgtempdir = os.path.join(workdir_cfg, "cache", book_id, "images")

        if os.path.exists(imgtempdir):
            shutil.rmtree(imgtempdir)

        Path(imgtempdir).mkdir(parents=True, exist_ok=True)
    
        if cover is not None:
            print("Looking for cover image")
            coverpath = os.path.join(flidir_cfg, "covers")
            if os.path.isfile(os.path.join(flidir_cfg, "covers", file_loc + ".zip")):
                with ZipFile(os.path.join(flidir_cfg, "covers", file_loc + ".zip"), 'r') as zip_ref:
                    zip_ref.extract(file_name_base, imgtempdir)
                with Image.open(os.path.join(imgtempdir, file_name_base)) as img:
                    img.save(os.path.join(imgtempdir, "cover.png"))
                os.remove(os.path.join(imgtempdir, file_name_base))
                with open(os.path.join(imgtempdir, "cover.png"), "rb") as cf:
                    cover_encoded = base64.b64encode(cf.read()).decode('utf-8')
                    child = ET.SubElement(fb2root, 'binary')
                    child.text = cover_encoded
                    child.set("content-type", "image/png")
                    child.set("id", "cover")
            else:
                print("❗ Warning: cover not found")
        
        if len(images) > 0:
            print(f"Looking for images {','.join(images)}")
            imgpath = os.path.join(flidir_cfg, "images")
            with ZipFile(os.path.join(flidir_cfg, "images", file_loc + ".zip"), 'r') as zip_ref:
                for f in zip_ref.namelist():
                    if f.startswith(file_name_base + '/'):
                        zip_ref.extract(f, imgtempdir)

            for im in images:
                if os.path.isfile(os.path.join(imgtempdir, file_name_base, im)):
                    with Image.open(os.path.join(imgtempdir, file_name_base, im)) as img:
                        img.save(os.path.join(imgtempdir, im + ".png"))
                    os.remove(os.path.join(imgtempdir, file_name_base, im))
                    with open(os.path.join(imgtempdir, im + ".png"), "rb") as imf:
                        img_encoded = base64.b64encode(imf.read()).decode('utf-8')
                        child = ET.SubElement(fb2root, 'binary')
                        child.text = img_encoded
                        child.set("content-type", "image/png")
                        child.set("id", im)
                else:
                    print(f"❗ Warning: image {im} not found")
        fb2tree.write(os.path.join(cache_path, filename), encoding="utf-8", xml_declaration=True)
    else:
        shutil.copy(os.path.join(cache_path, file_name_raw), os.path.join(cache_path, filename))
    print(f"Send file {os.path.join(cache_path, filename)}")
    return os.path.join(cache_path, filename)


class CustomLibraryHandler(http.server.SimpleHTTPRequestHandler):
    db_connection = None
    db_cursor = None
        
    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        url_path = parsed_url.path
        query_params = urllib.parse.parse_qs(parsed_url.query)

        if url_path == "/" or self.path == "/index.html":
            if not os.path.exists(HTML_FILE):
                self.send_error(404, f"File Not Found: {HTML_FILE} must be in the same directory.")
                return

            with open(HTML_FILE, "r", encoding="utf-8") as f:
                html_content = f.read()

            response_bytes = html_content.encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(response_bytes)))
            self.end_headers()

            self.wfile.write(response_bytes)

        elif url_path == "/database.zip":
            if not os.path.exists(FULL_DB_PATH):
                self.send_error(404, f"Database archive file not found at: {FULL_DB_PATH}")
                return

            file_size = os.path.getsize(FULL_DB_PATH)

            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(file_size))
            self.end_headers()

            with open(FULL_DB_PATH, "rb") as f:
                while chunk := f.read(65536):
                    self.wfile.write(chunk)

        elif url_path == "/download":
            id_list = query_params.get("id")
            if not id_list:
                self.send_error(400, "Bad Request: Missing 'id' parameter.")
                return
            
            target_id = id_list[0]
            
            if self.db_connection is None:
                self.db_connection = sqlite3.connect(Path(FULL_DB_PATH).with_suffix(".db"))
            if self.db_cursor is None:
                self.db_cursor = self.db_connection.cursor()

            file_to_send = lib_get_filename(self.db_cursor, target_id)
            
            if not file_to_send or not os.path.exists(file_to_send):
                self.send_error(404, f"Requested book file for ID {target_id} could not be located on disk.")
                return

            file_size = os.path.getsize(file_to_send)
            base_filename = os.path.basename(file_to_send)

            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(file_size))
            self.send_header("Content-Disposition", f'attachment; filename="{base_filename}"')
            self.end_headers()

            with open(file_to_send, "rb") as f:
                while chunk := f.read(65536):
                    self.wfile.write(chunk)

        else:
            super().do_GET()

def start_server():
    handler = CustomLibraryHandler
    handler.log_message = lambda *args: None

    socketserver.TCPServer.allow_reuse_address = True
    
    with socketserver.TCPServer((HOST, PORT), handler) as httpd:
        srvhost = HOST
        if HOST == "" or HOST == "localhost" or HOST == "127.0.0.1":
            srvhost = "localhost"
        print(f"🌍 Local server routing active at http://{srvhost}:{PORT}")
        httpd.serve_forever()


def create_table(conn, cursor, schema):
    sql = "CREATE TABLE tb_catalog (id INTEGER PRIMARY KEY, LOCATION_COL TEXT, " + "_COL TEXT, ".join(schema) + "_COL TEXT);"
    cursor.executescript(sql)
    conn.commit()
    cursor.execute("UPDATE tb_catalog_state SET STATE_COL = 1;")
    conn.commit()

def db_init(flidir, catfile, workdir):
    dbversion = ""
    catschema = []
    dbstate = 0

    cattempdir = os.path.join(workdir, "ctemp")

    if os.path.exists(cattempdir):
        shutil.rmtree(cattempdir)

    Path(cattempdir).mkdir(parents=True, exist_ok=True)

    with ZipFile(os.path.join(flidir, catfile), 'r') as zip_ref:
        with zip_ref.open("version.info") as info_file:
            with io.TextIOWrapper(info_file, encoding='utf-8') as info:
                content = info.read()
                dbversion = content.strip()
                print("dbversion = ", dbversion)

    try:
        dbconn = sqlite3.connect(os.path.join(workdir, "catalog_%s.db" % dbversion))
        cursor = dbconn.cursor()
        cursor.execute("SELECT count(name) FROM sqlite_master WHERE type='table' AND name=?", ("tb_catalog_state",))
        exists = cursor.fetchone()[0] == 1
        if not exists:
            cursor.executescript("CREATE TABLE tb_catalog_state (STATE_COL INT);")
            dbconn.commit()
            cursor.executescript("CREATE TABLE tb_collection_info (ID_COL INT, VALUE_COL TEXT);")
            dbconn.commit()
            cursor.execute("INSERT INTO tb_catalog_state (STATE_COL) VALUES (0);")
            dbstate = 0
            dbconn.commit()
        else:
            cursor.execute("SELECT STATE_COL FROM tb_catalog_state;")
            stateval = cursor.fetchone()
            print("DB state: ", stateval[0])
            dbstate = stateval[0]
            
        if dbstate < 3:
            with ZipFile(os.path.join(flidir, catfile), 'r') as zip_ref:
                zip_ref.extractall(cattempdir)
            with open(os.path.join(cattempdir, "structure.info"), "r") as info:
                content = info.read()
                catschema = content.strip().split(";")
            with open(os.path.join(cattempdir, "collection.info"), "r", encoding='utf-8') as info:
                content = info.readlines()
                cursor.executescript("DELETE FROM tb_collection_info;")
                dbconn.commit()
                id_tmp = 0
                ins_sql = "INSERT INTO tb_collection_info (ID_COL, VALUE_COL) VALUES (?,?);"
                for infoline in content:
                    cursor.execute(ins_sql, (id_tmp, infoline))
                    id_tmp = id_tmp + 1
                dbconn.commit()
            if dbstate == 0:
                print("❗ Catalog does not exist - create")
                create_table(dbconn, cursor, catschema)
                dbstate = 1
            elif dbstate == 2:
                cursor.executescript("DELETE FROM tb_catalog;")
                dbconn.commit()
                cursor.execute("UPDATE tb_catalog_state SET STATE_COL = 1;")
                dbconn.commit()
                dbstate = 1
            if dbstate == 1:
                catfiles = os.listdir(cattempdir)
                print("Found %s cat files" % len(catfiles))
                ins_sql = "INSERT INTO tb_catalog (LOCATION_COL," + "_COL,".join(catschema) + "_COL) VALUES (?,%s);" % ",".join(list("?" * len(catschema)))
                for cf in catfiles:
                    catfilep = Path(cf)
                    if catfilep.suffix != ".inp":
                        continue
                    print(f"Reading: {catfilep.stem}{catfilep.suffix}")
                    cursor.execute("UPDATE tb_catalog_state SET STATE_COL = 2;")
                    dbconn.commit()
                    with open(os.path.join(cattempdir, cf), "r", encoding='utf-8') as inp:
                        lines = inp.readlines()
                        data_to_insert = []
                        for line in lines:
                            rowdata = [catfilep.stem] + line.strip().split("\x04")[:len(catschema)]
                            data_to_insert.append(tuple(rowdata))
                        cursor.executemany(ins_sql, data_to_insert)
                        dbconn.commit()
                print("Creating indexes")
                sql = "CREATE INDEX IF NOT EXISTS idx_author ON tb_catalog(AUTHOR_COL);"
                cursor.executescript(sql)
                sql = "CREATE INDEX IF NOT EXISTS idx_title ON tb_catalog(TITLE_COL);"
                cursor.executescript(sql)
                sql = "CREATE INDEX IF NOT EXISTS idx_lang ON tb_catalog(LANG_COL);"
                cursor.executescript(sql)
                cursor.execute("UPDATE tb_catalog_state SET STATE_COL = 3;")
                dbconn.commit()
                dbstate = 3
                if os.path.exists(os.path.join(workdir, "catalog_%s.zip" % dbversion)):
                    os.remove(os.path.join(workdir, "catalog_%s.zip" % dbversion))

        if dbstate == 3 and not os.path.isfile(os.path.join(workdir, "catalog_%s.zip" % dbversion)):
            print("Compressing DB")
            with ZipFile(os.path.join(workdir, "catalog_%s.zip" % dbversion), 'w', compression=ZIP_DEFLATED) as zipf:
                zipf.write(os.path.join(workdir, "catalog_%s.db" % dbversion))

        cursor.execute("SELECT COUNT(*) FROM tb_catalog;")
        total_recs = cursor.fetchone()[0]
        print("Total records:", total_recs)

        cursor.close()
        dbconn.close()
        if dbstate == 3 and os.path.isfile(os.path.join(workdir, "catalog_%s.zip" % dbversion)):
            return os.path.join(workdir, "catalog_%s.zip" % dbversion)
        else:
            print("❌ DB file %s does not exists" % os.path.join(workdir, "catalog_%s.zip" % dbversion))
            return None
        
    except sqlite3.Error as error:
        print("❌ db connection error", error)
        return None
    except Exception as e:
        print(f"❌ An error occurred: {e}")
        return None

if __name__ == "__main__":
    
    if flidir_cfg == "":
        flidir_cfg = os.getenv('FLIDIR_CFG')
        if flidir_cfg is None:
            print("❌ The library path (flidir_cfg) is not configured.")
            exit(1)

    if catfile_cfg == '$':
        catfile_cfg = Path(flidir_cfg).name + '.inpx'
        print(f"Assume catalog file is {os.path.join(flidir_cfg, catfile_cfg)}")

    FULL_DB_PATH = db_init(flidir_cfg, catfile_cfg, workdir_cfg)
    
    if FULL_DB_PATH is not None:
        print("Use DB", FULL_DB_PATH)
        server_thread = threading.Thread(target=start_server, daemon=True)
        server_thread.start()
        time.sleep(0.5)
        if HOST == "" or HOST == "localhost" or HOST == "127.0.0.1":
            webbrowser.open(f"http://localhost:{PORT}/index.html")

        try:
            while server_thread.is_alive():
                time.sleep(0.1)
        except KeyboardInterrupt:
            print("\nServer shutting down.")

