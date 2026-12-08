import logging

# The HTTP client logs every request's full address at INFO. Instagram calls carry the access
# token there, and token exchanges carry the Meta app secret, so those lines must never reach
# the service logs, whatever level an entry point (web, worker, CLI) turns logging up to.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
