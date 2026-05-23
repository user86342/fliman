# Ligtweight book collection manager

## Purpose

This script is designed to search for books in collections with an INPX-formatted catalog.

## Features

- Python based - works wherever Python runs.
- Fast and simple - easy to customize
- Use SQLite for live search on client side (in browser)
- Both local and remote UI modes
- No build required, minimum dependencies

## Getting started

- Create a directory and copy fliman.py and index.html there. By default, temporary files will be created in the current directory. Custom temporary files location can be specified in variable `workdir_cfg`. Required disk space depends on the collection size.
- Open fliman.py in a text editor and configure `flidir_cfg` variable (`FLIDIR_CFG` environment variable can be used as well). 
- If inpx file name is not the same as collection directory name, change `catfile_cfg` variable to set the inpx file name explicitly (e.g. `catfile_cfg="my_collection.inpx"`).
- Install required Python modules:
```
pip install pillow pillow-jxl-plugin
pip install anyascii
pip install py7zr
```
- Run the script `python fliman.py`

By default the script will read and index the collection. This may take a while at the very first run. Then default browser will be started to display the UI.
For server mode, set the HOST variable: `HOST="0.0.0.0"`
Exit - Ctrl+C

To update (re-index) collection, just delete `catalog_xxxxxxxx.*` files or reconfigure `flidir_cfg` to a new collection location.
