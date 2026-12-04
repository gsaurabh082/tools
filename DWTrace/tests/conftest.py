import os

# Keep the log index from warming in the background during tests; individual tests that need it build it explicitly.
os.environ.setdefault('DWTRACE_WARM_LOGS', '0')
