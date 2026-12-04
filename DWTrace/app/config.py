import os
from pathlib import Path
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / '.env', encoding='utf-8-sig')
SOURCE_ROOT = Path(os.getenv('DWTRACE_SOURCE_ROOT', str(Path.home() / 'project/dosewatch-all')))
DICTIONARIES_ROOT = Path(os.getenv('DWTRACE_DICTIONARIES_ROOT', str(Path.home() / 'project/Dictionaries')))
