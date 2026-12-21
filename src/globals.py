import discord
import json
import sqlite3
import os
import sys

from discord.ext import commands, tasks
from urllib.parse import urlencode

DEV_MODE = os.getenv('DEV_MODE', 'false').lower() == 'true'

# Enable intents (Members intent is mandatory for role manipulation)
intents = discord.Intents.default()
# intents.message_content = True
intents.members = True

COMMAND_PREFIX = '/'

bot = commands.Bot(
    command_prefix=COMMAND_PREFIX, 
    intents=intents,
    max_messages=None,
    chunk_guilds_at_startup=False,
    member_cache_flags=discord.MemberCacheFlags.none()
)

bot.remove_command('help')

API_URL_PROFILE = 'https://api.gametools.network/bf6/profile/'
API_URL_STATS = 'https://api.gametools.network/bf6/stats/'
API_URL_SEARCH = 'https://api.gametools.network/bfglobal/search/'

def build_api_url(name: str, pf: str, nucleus_id: str, player_id: str) -> str:
    # default params
    params = {
        'platform': pf,
        'skip_battlelog': True,
        'lang': 'en-us',
    }

    if nucleus_id: params['nucleus_id'] = nucleus_id
    if player_id: params['playerid'] = player_id

    # 2/3 have to be present, fill with name if one's missing.
    # also covers case where nucleus and player is missing.
    if not nucleus_id or not player_id: params['name'] = name

    return f"{API_URL_PROFILE}?{urlencode(params)}"

def build_api_url_stats(name: str, pf: str) -> str:
    params = urlencode({'name': name, 'platform': pf})
    return f"{API_URL_STATS}?{params}"

file_folder = '/data'

def get_db_path():
    os.makedirs(file_folder, exist_ok=True)
    return os.path.join(file_folder, 'main.db')

# have more shots at api if productino mode
# may cause some limits but i dont know before not trying
API_MAX_RETRIES = 3 if DEV_MODE else 6

DB_DATA_FILE    = 'data'
DB_CONFIG_FILE  = 'config'

VALID_PLATFORMS = {'EA'}
DEFAULT_PLATFORM = 'EA'

AUTO_UPDATE_TIMER_HOURS : int = 3
COMMAND_REQUEST_COOLDOWN: int = 2  # in seconds, how often a command can be called.


# CHANNEL_CHECK_EXEMPT = ['set-channel', 'set-authorised-role', 'show-authorised-role']

running_loops: dict[int, tasks.Loop] = {}

def log(guild: discord.Guild | int, message: str):
    def get_caller() -> str:
        try: return sys._getframe(2).f_code.co_name
        except ValueError: return "Unknown"
    print(f'[server:{guild.name if isinstance(guild, discord.Guild) else guild}] (func:{get_caller()}) msg: {message}')

def get_conn():
    conn = sqlite3.connect(get_db_path())
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS {DB_DATA_FILE} (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS {DB_CONFIG_FILE} (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    return conn

def load_config() -> dict:
    conn = get_conn()
    rows = conn.execute(f'SELECT key, value FROM {DB_CONFIG_FILE}').fetchall()
    conn.close()
    return {key: json.loads(value) for key, value in rows}

def save_config(config: dict):
    if not isinstance(config, dict):
        print('Returning! No config provided for save_config.')
        return

    conn = get_conn()
    for key, value in config.items():
        conn.execute(
            f'INSERT OR REPLACE INTO {DB_CONFIG_FILE} (key, value) VALUES (?, ?)',
            (key, json.dumps(value))
        )
    conn.commit()
    conn.close()

def delete_config_key(server_key: str):
    conn = get_conn()
    conn.execute(f'DELETE FROM {DB_CONFIG_FILE} WHERE key = ?', (server_key,))
    conn.commit()
    conn.close()

def delete_data_key(server_key: str):
    conn = get_conn()
    conn.execute(f'DELETE FROM {DB_DATA_FILE} WHERE key = ?', (server_key,))
    conn.commit()
    conn.close()
