"""Provisioning for the DWTrace Java agent: events directory, shared salt and the JVM options to attach it.

Nothing here touches the DoseWatch repositories or installations. The agent is attached to a JVM with -javaagent, which the
operator adds to the startup options of the translator host (WildFly) and of the dicom-listener.
"""
import os
import secrets
from pathlib import Path
from app.config import BASE

AGENT_JAR = BASE / 'agent' / 'dist' / 'dwtrace-agent.jar'
SALT_FILE = BASE / 'data' / 'trace.salt'
DEFAULT_EVENTS = BASE / 'data' / 'events'


def events_dir():
    return Path(os.getenv('DWTRACE_EVENTS_DIR') or DEFAULT_EVENTS)


def salt():
    """Same salt for every agent JVM and for this reader. An environment value wins; otherwise one is created once."""
    configured = os.getenv('DWTRACE_EVENTS_SALT')
    if configured is not None:
        return configured
    try:
        if SALT_FILE.exists():
            return SALT_FILE.read_text(encoding='utf-8').strip()
        SALT_FILE.parent.mkdir(parents=True, exist_ok=True)
        value = secrets.token_hex(16)
        SALT_FILE.write_text(value, encoding='utf-8')
        return value
    except OSError:
        return ''


def _posix(path):
    return str(path).replace('\\', '/')


def agent_argument(component, directory=None, value=None):
    """The value after '=' in -javaagent. Tag events are written by the translator host, ingestion events by both."""
    flags = {'translator': 'tags=true;ingestion=false', 'serphylink': 'tags=false;ingestion=true', 'listener': 'tags=false;ingestion=true',
             'all': 'tags=true;ingestion=true'}[component]
    return f"{flags};dir={_posix(directory or events_dir())};salt={value if value is not None else salt()}"


def setup():
    jar = AGENT_JAR
    directory = events_dir()
    exists = jar.is_file()
    options = {name: f"-javaagent:{_posix(jar)}={agent_argument(name)}" for name in ('translator', 'serphylink', 'listener')}
    return {
        'agent_jar': _posix(jar), 'agent_jar_present': exists,
        'build': 'Run agent/build.sh (or agent/build.ps1) to build and copy the jar.' if not exists else None,
        'events_directory': _posix(directory), 'events_directory_exists': directory.is_dir(),
        'salt_source': 'DWTRACE_EVENTS_SALT' if os.getenv('DWTRACE_EVENTS_SALT') is not None else str(SALT_FILE.name),
        'jvm_options': options,
        'where_to_add': {
            'translator': 'The JVM that runs the DoseWatch translator (WildFly standalone.conf JAVA_OPTS).',
            'serphylink': 'The JVM that runs SerphyLink (WildFly standalone.conf JAVA_OPTS). This is usually the same server as the translator; '
                          'then use one -javaagent with tags=true;ingestion=true.',
            'listener': 'The dicom-listener JVM: java <option> -jar dicom-listener.jar'},
        'notes': ['The agent installs nothing unless a flag is true, and a failure inside it never stops the application.',
                  'JVM prints "Sharing is only supported for boot loader classes" when an agent is attached; it is harmless (add -Xshare:off to silence it).',
                  'Use the same salt everywhere. It lets DWTrace match hashed study references and keeps raw UIDs out of the files.',
                  'Events cover reads and decisions made while the agent was attached; earlier studies stay Unknown.',
                  'If the translator and DWTrace run on different machines, copy or mount the events directory and set DWTRACE_EVENTS_DIR.'],
    }
