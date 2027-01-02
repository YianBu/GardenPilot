import logging

def alert_error(message, *args, **kwargs):
    logging.getLogger(__name__).error("%s", message)


def alert_info(message, *args, **kwargs):
    logging.getLogger(__name__).info("%s", message)
