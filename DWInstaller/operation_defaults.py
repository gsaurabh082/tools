"""Resolve local defaults without replacing explicit false, zero or empty lists."""
from copy import deepcopy
import ntpath
from typing import ClassVar
from pydantic import BaseModel, model_validator

reader = lambda: {}
# These describe a particular action, target or approval, never a preference.
RUNTIME = {'host', 'username', 'password', 'targets', 'action', 'operation', 'apply',
           'confirmation', 'plan_tokens', 'resume_from', 'role', 'upgrade_from_version',
           'upgrade_backup_reference', 'db_password'}
PRIVATE = {'password', 'db_password', 'license_key', 'serphy_password', 'admin_password',
           'current_root_password', 'new_root_password', 'zip_url', 'varfile_overrides'}
LEGACY_SHARED = {'install_root', 'staging_dir', 'data_dir', 'jms_dir', 'mysql_path'}


def configured(section, fields, defaults=None):
    defaults = reader() if defaults is None else defaults
    legacy = set(fields) if section == 'install' else LEGACY_SHARED & set(fields)
    result = {key: deepcopy(defaults[key]) for key in legacy - RUNTIME if key in defaults}
    installation = defaults.get('install', {})
    if section != 'install' and isinstance(installation, dict):
        result.update({key: deepcopy(value) for key, value in installation.items() if key in LEGACY_SHARED & set(fields)})
    if section == 'database':
        for field, source in {'port': 'mysql_port', 'user': 'db_user', 'database': 'db_name'}.items():
            if source in defaults: result[field] = deepcopy(defaults[source])
    if section == 'manual':
        database = defaults.get('database', {})
        if isinstance(database, dict):
            for field, source in {'db_user': 'user', 'db_port': 'port'}.items():
                if source in database: result[field] = deepcopy(database[source])
    scoped = defaults.get(section, {})
    if isinstance(scoped, dict):
        result.update({key: deepcopy(value) for key, value in scoped.items() if key in fields and key not in RUNTIME})
    if section == 'manual' and 'my_ini' not in result and result.get('data_dir'):
        result['my_ini'] = ntpath.join(result['data_dir'], 'my.ini')
    if section == 'uninstall' and 'data_paths' not in result and result.get('install_root'):
        result['data_paths'] = [ntpath.join(result['install_root'], path) for path in ('data', 'secrets.json')]
    return result


class SavedDefaults(BaseModel):
    defaults_section: ClassVar[str] = ''

    @model_validator(mode='before')
    @classmethod
    def apply_saved_defaults(cls, value):
        if not isinstance(value, dict) or not cls.defaults_section: return value
        result = dict(value)
        values = configured(cls.defaults_section, cls.model_fields)
        if cls.defaults_section == 'install' and (result.get('installation_mode') or values.get('installation_mode')) == 'upgrade':
            values.pop('varfile_overrides', None)
        for key, field in cls.model_fields.items():
            if key in RUNTIME or (field.is_required() and key not in values): continue
            given = result.get(key)
            blank = given is None or given == '' or (isinstance(given, str) and key not in PRIVATE and not given.strip())
            if key not in result or blank:
                fallback = values.get(key)
                if fallback is None or fallback == '': fallback = field.get_default(call_default_factory=True)
                result[key] = deepcopy(fallback)
        return result


def database_password(user, supplied='', use_saved=True, defaults=None, section='database'):
    if supplied or not use_saved: return supplied
    defaults = reader() if defaults is None else defaults
    scoped = defaults.get(section, {})
    if isinstance(scoped, dict):
        field = 'db_user' if section == 'manual' else 'user'
        password = 'db_password' if section == 'manual' else 'password'
        if scoped.get(field, 'root') == user and scoped.get(password): return str(scoped[password])
    database = defaults.get('database', {})
    if isinstance(database, dict) and database.get('user', 'root') == user and database.get('password'):
        return str(database['password'])
    return str(defaults.get('new_root_password', '')) if user == 'root' else ''


def public_section(model):
    """Only whitelisted model fields, never arbitrary local settings or credentials."""
    values = configured(model.defaults_section, model.model_fields)
    result = {}
    for key, field in model.model_fields.items():
        if key in RUNTIME | PRIVATE or (field.is_required() and key not in values): continue
        value = values.get(key, field.get_default(call_default_factory=True))
        if value is None or value == '': value = field.get_default(call_default_factory=True)
        result[key] = deepcopy(value)
    return result
