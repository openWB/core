import functools
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import threading
from typing import Optional, Union
import typing_extensions
import re
import io
import os
import shutil

from helpermodules.constants import RAMDISK_PATH
from helpermodules.logging_context import OcppContextFilter

FORMAT_STR_DETAILED = '%(asctime)s - {%(name)s:%(lineno)s} - {%(levelname)s:%(threadName)s} - %(message)s'
FORMAT_STR_OCPP = '%(asctime)s - {%(name)s:%(lineno)s} - {%(levelname)s:%(ocpp_context)s} - %(message)s'
FORMAT_STR_SHORT = '%(asctime)s - %(message)s'
PERSISTENT_LOG_PATH = str(Path(__file__).resolve().parents[2]) + '/data/log/'
NUMBER_OF_LOGFILES = 3

KNOWN_SENSITIVE_FIELDS = [
    'password', 'secret', 'token', 'apikey', 'access_token',
    'refresh_token', 'accesstoken', 'refreshtoken', 'client_secret',
    'api_key', 'secret_key', 'access_key', 'psk_key', 'rscp_key', 'email'
]
REDACTION_PATTERNS = [
    (r'({field})[=:]([^\s&]+)', r'\1=***REDACTED***'),  # field=value, i.e. for URL query parameters
    # JSON/dict formatted data: "field": "value", 'field': 'value' and 'field': "value" (repr of a value with an
    # apostrophe). Keys that only end in a known field are redacted too, i.e. portal_password or sponsor_token.
    # A value ends at its closing quote, an escaped quote belongs to the value.
    (r'"([\w.-]*{field})"\s*:\s*"((?:\\.|[^"\\])*)"', r'"\1": "***REDACTED***"'),
    (r"'([\w.-]*{field})'\s*:\s*'((?:\\.|[^'\\])*)'", r"'\1': '***REDACTED***'"),
    (r"'([\w.-]*{field})'\s*:\s*\"((?:\\.|[^\"\\])*)\"", r"'\1': '***REDACTED***'"),
]
# Credentials in a URL (scheme://user:password@host/) carry no field name for REDACTION_PATTERNS
# to key on. The user name is kept, it is useful when diagnosing authentication problems.
URL_CREDENTIALS_PATTERN = (r'(\w+://[^/\s:@]*):[^/\s]+@', r'\1:***REDACTED***@')
# One-time OAuth codes in redirect URLs (...?code=<value>). Short values like code=200 are status codes and are kept.
AUTH_CODE_PATTERN = (r'(?<![\w-])(code)=[^\s&"\'<>]{8,}', r'\1=***REDACTED***')
# JWTs and similar base64url tokens, which all start with the encoded '{"'
JWT_PATTERN = (r'eyJ[\w-]{16,}(?:\.[\w-]+)*', '***REDACTED***')
# Vehicle identification number: the last 8 characters identify the single vehicle, the first 9 only name the model.
VIN_PATTERN = (r'(?<![A-Za-z0-9])(?=[A-HJ-NPR-Z0-9]*[A-HJ-NPR-Z])(?=[A-HJ-NPR-Z0-9]*[0-9])([A-HJ-NPR-Z0-9]{9})'
               r'[A-HJ-NPR-Z0-9]{8}(?![A-Za-z0-9])', r'\1XXXXXXXX')


def redact_sensitive_info(message: str, additional_fields: Optional[list] = None) -> str:
    """
    Redacts sensitive information from the given message.

    This function replaces occurrences of known sensitive fields and their values
    in the message with a redaction placeholder (***REDACTED***). The fields to be
    redacted are defined in the KNOWN_SENSITIVE_FIELDS list. The function uses
    predefined patterns to identify and replace the sensitive information.

    Passwords given as URL credentials (scheme://user:password@host/), OAuth codes (code=...), JWTs and the last 8
    characters of a VIN are redacted as well, those carry no field name to key on.

    Args:
        message (str): The log message to be redacted.

    Returns:
        str: The redacted log message.
    """
    fields_to_redact = KNOWN_SENSITIVE_FIELDS + (additional_fields or [])
    for pattern, replacement in (URL_CREDENTIALS_PATTERN, AUTH_CODE_PATTERN, JWT_PATTERN, VIN_PATTERN):
        message = re.sub(pattern, replacement, message)
    for field in fields_to_redact:
        for pattern, replacement in REDACTION_PATTERNS:
            # the underscore is optional: access_key also matches accessKey
            pattern = pattern.replace('{field}', field.replace('_', '_?'))
            message = re.sub(pattern, replacement, message, flags=re.IGNORECASE)
    return message


class RedactingFilter(logging.Filter):
    """
    A logging filter that redacts sensitive information from log messages.

    This filter replaces occurrences of known sensitive fields and their values
    in the log message with a redaction placeholder (***REDACTED***). The fields to be
    redacted are defined in the KNOWN_SENSITIVE_FIELDS list. Additional fields to be
    redacted can be specified using the 'redact_fields' key in the 'extra' parameter
    when logging.

    Example:
        log.debug("sample data with redaction=" + dumps(data, indent=4), extra={'redact_fields': 'username,password'})

    Args:
        name (str): The name of the filter.
    """

    def __init__(self, name: str = ''):
        super().__init__(name)

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Redacts sensitive information from the log record's message.

        This method formats the log message with its arguments, applies the redaction
        logic to replace sensitive information, and updates the log record's message.

        Args:
            record (logging.LogRecord): The log record to be filtered.
            extra (dict, optional): Additional fields to be redacted, specified using the 'redact_fields' key.

        Returns:
            bool: True to indicate that the log record should be processed.
        """

        message = record.getMessage()  # required for lazy formatting like urllib3

        additional_fields = getattr(record, 'redact_fields', '')
        fields_to_redact = KNOWN_SENSITIVE_FIELDS + [
            field.strip() for field in additional_fields.split(',') if field.strip()]
        record.msg = redact_sensitive_info(message, fields_to_redact)
        record.args = ()
        return True


def filter_neg(name: str, record) -> bool:
    if name in record.threadName:
        return False
    return True


def filter_pos(name: str, record) -> bool:
    if name in record.threadName:
        return True
    return False


class InMemoryLogHandler(logging.Handler):
    def __init__(self, base_handler=None, max_size_mb=50):
        super().__init__()
        self.base_handler = base_handler
        self.log_stream = io.StringIO()
        self.has_warning_or_error = False
        self.max_size_bytes = max_size_mb * 1024 * 1024  # Convert MB to bytes
        self.line_count = 0

    def emit(self, record):
        if self.base_handler is None or self.base_handler.filter(record):
            msg = self.format(record)
            self.log_stream.write(msg + '\n')
            self.line_count += 1

            # Check size every 100 lines to avoid performance overhead
            if self.line_count % 100 == 0:
                current_size = len(self.log_stream.getvalue().encode('utf-8'))
                if current_size > self.max_size_bytes:
                    self._truncate_logs()

            if record.levelno >= logging.WARNING:
                self.has_warning_or_error = True

    def _truncate_logs(self):
        """Keep only the last 25% of logs when size limit is exceeded"""
        current_logs = self.log_stream.getvalue()
        lines = current_logs.split('\n')

        # Keep only the last 25% of lines
        keep_count = max(100, len(lines) // 4)  # At least 100 lines
        kept_lines = lines[-keep_count:]

        # Reset the stream with truncated content
        self.log_stream = io.StringIO()
        self.log_stream.write('\n'.join(kept_lines))
        self.line_count = len(kept_lines)

    def get_logs(self):
        return self.log_stream.getvalue()

    def clear(self):
        self.log_stream = io.StringIO()
        self.has_warning_or_error = False
        self.line_count = 0


def clear_in_memory_log_handler(logger_name: Optional[str] = None) -> None:
    if logger_name is None:
        # Clear all in-memory log handlers
        for handler in in_memory_log_handlers.values():
            handler.clear()
    else:
        # Clear specified in-memory log handler
        if logger_name in in_memory_log_handlers:
            in_memory_log_handlers[logger_name].clear()


def write_logs_to_file(logger_name: Optional[str] = None) -> None:
    def rotate_logs(base_path: Union[str, os.PathLike], name: str):
        # Rotate the log files
        for i in range(NUMBER_OF_LOGFILES-1, 0, -1):
            src = os.path.join(base_path, f'{name}.previous{i}.log')
            dst = os.path.join(base_path, f'{name}.previous{i+1}.log')
            if os.path.exists(src):
                shutil.move(src, dst)
        # Move the current log to previous1
        current_log = os.path.join(base_path, f'{name}.current.log')
        if os.path.exists(current_log):
            shutil.move(current_log, os.path.join(base_path, f'{name}.previous1.log'))

    def combine_logs(base_path: Union[str, os.PathLike], name: str):
        latest_log_path = os.path.join(base_path, f'{name}.latest.log')
        with open(latest_log_path, 'w') as latest_log:
            for i in range(NUMBER_OF_LOGFILES-1, -1, -1):
                log_file = os.path.join(
                    base_path, f'{name}.previous{i}.log') if i > 0 else os.path.join(base_path, f'{name}.current.log')
                if os.path.exists(log_file):
                    with open(log_file, 'r') as f:
                        latest_log.write(f.read())

    if logger_name is None:
        # Write logs for all in-memory log handlers
        for name, handler in in_memory_log_handlers.items():
            logs = handler.get_logs()
            if logs:
                rotate_logs(RAMDISK_PATH, name)
                with open(os.path.join(RAMDISK_PATH, f'{name}.current.log'), 'w') as f:
                    f.write(logs)
                combine_logs(RAMDISK_PATH, name)

                # If any warning or error messages were logged, create a -warning copy
                if handler.has_warning_or_error:
                    with open(os.path.join(RAMDISK_PATH, f'{name}.latest-warning.log'), 'w') as f:
                        f.write(logs)

    else:
        # Write logs for specified in-memory log handler
        if logger_name in in_memory_log_handlers:
            handler = in_memory_log_handlers[logger_name]
            logs = handler.get_logs()
            if logs:
                rotate_logs(RAMDISK_PATH, logger_name)
                with open(os.path.join(RAMDISK_PATH, f'{logger_name}.current.log'), 'w') as f:
                    f.write(logs)
                combine_logs(RAMDISK_PATH, logger_name)

                # If any warning or error messages were logged, create a -warning copy
                if handler.has_warning_or_error:
                    with open(os.path.join(RAMDISK_PATH, f'{logger_name}.latest-warning.log'), 'w') as f:
                        f.write(logs)


# The totals subprocess needs its own log file, including messages from process_log.
# In the main process, process_log must keep propagating to main log.
def setup_generate_totals_logging(include_process_log: bool = False) -> None:
    generate_totals_log = logging.getLogger("generate_totals")
    generate_totals_log.setLevel(logging.DEBUG)
    generate_totals_log.propagate = False
    RAMDISK_PATH.mkdir(parents=True, exist_ok=True)
    handler = next(
        (handler for handler in generate_totals_log.handlers
         if isinstance(handler, RotatingFileHandler)
         and handler.baseFilename == str(RAMDISK_PATH / 'generate_totals.log')),
        None,
    )
    if handler is None:
        handler = RotatingFileHandler(RAMDISK_PATH / 'generate_totals.log', maxBytes=5 * 1000000, backupCount=1)
        handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
        handler.addFilter(RedactingFilter())
        generate_totals_log.addHandler(handler)

    if include_process_log:
        process_log = logging.getLogger("helpermodules.measurement_logging.process_log")
        process_log.setLevel(logging.DEBUG)
        process_log.propagate = False
        if handler not in process_log.handlers:
            process_log.addHandler(handler)


def setup_logging() -> None:
    def mb_to_bytes(megabytes: float) -> int:
        return int(megabytes * 1000000)

    global in_memory_log_handlers
    in_memory_log_handlers = {name: InMemoryLogHandler() for name in ["main", "internal_chargepoint"]}
    # to do: add smarthome and soc to in_memory_log_handlers, needs updates in individual thread calls

    # Main logger
    main_file_handler = RotatingFileHandler(RAMDISK_PATH / 'main.log', maxBytes=mb_to_bytes(5), backupCount=4)
    main_file_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    main_file_handler.addFilter(RedactingFilter())
    in_memory_log_handlers["main"] = InMemoryLogHandler(main_file_handler)
    in_memory_log_handlers["main"].setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    logging.basicConfig(level=logging.DEBUG, handlers=[main_file_handler, in_memory_log_handlers["main"]])
    logging.getLogger().handlers[0].addFilter(functools.partial(filter_neg, "soc"))
    logging.getLogger().handlers[0].addFilter(functools.partial(filter_neg, "Internal Chargepoint"))
    logging.getLogger().handlers[0].addFilter(functools.partial(filter_neg, "smarthome"))

    # Chargelog logger
    chargelog_log = logging.getLogger("chargelog")
    chargelog_log.propagate = False
    chargelog_file_handler = RotatingFileHandler(
        RAMDISK_PATH / 'chargelog.log', maxBytes=mb_to_bytes(2), backupCount=1)
    chargelog_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    chargelog_file_handler.addFilter(RedactingFilter())
    chargelog_log.addHandler(chargelog_file_handler)

    # Data migration logger
    data_migration_log = logging.getLogger("data_migration")
    data_migration_log.propagate = False
    data_migration_file_handler = RotatingFileHandler(
        PERSISTENT_LOG_PATH + 'data_migration.log', maxBytes=mb_to_bytes(1), backupCount=1)
    data_migration_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    data_migration_file_handler.addFilter(RedactingFilter())
    data_migration_log.addHandler(data_migration_file_handler)

    # MQTT logger
    mqtt_log = logging.getLogger("mqtt")
    mqtt_log.propagate = False
    mqtt_file_handler = RotatingFileHandler(RAMDISK_PATH / 'mqtt.log', maxBytes=mb_to_bytes(3), backupCount=1)
    mqtt_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    mqtt_file_handler.addFilter(RedactingFilter())
    mqtt_log.addHandler(mqtt_file_handler)

    # Forecast logger
    forecast_log = logging.getLogger("forecast")
    forecast_log.propagate = False
    forecast_file_handler = RotatingFileHandler(RAMDISK_PATH / 'forecast.log', maxBytes=mb_to_bytes(1), backupCount=1)
    forecast_file_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    forecast_file_handler.addFilter(RedactingFilter())
    forecast_log.addHandler(forecast_file_handler)

    # Tariff logger (price provider requests and updates, not the charge control)
    tariff_log = logging.getLogger("tariff")
    tariff_log.propagate = False
    tariff_file_handler = RotatingFileHandler(RAMDISK_PATH / 'tariff.log', maxBytes=mb_to_bytes(1), backupCount=1)
    tariff_file_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    tariff_file_handler.addFilter(RedactingFilter())
    tariff_log.addHandler(tariff_file_handler)

    # Totals generation logger
    setup_generate_totals_logging()

    # OCPP logger (openWB control.ocpp package and the external ocpp library)
    ocpp_file_handler = RotatingFileHandler(RAMDISK_PATH / 'ocpp.log', maxBytes=mb_to_bytes(3), backupCount=1)
    ocpp_file_handler.setFormatter(logging.Formatter(FORMAT_STR_OCPP))
    ocpp_file_handler.addFilter(OcppContextFilter())
    ocpp_file_handler.addFilter(RedactingFilter())
    for ocpp_logger_name in ("control.ocpp", "ocpp"):
        ocpp_log = logging.getLogger(ocpp_logger_name)
        ocpp_log.propagate = False
        ocpp_log.addHandler(ocpp_file_handler)

    # Steuve control command logger
    steuve_control_command_log = logging.getLogger("steuve_control_command")
    steuve_control_command_log.propagate = False
    steuve_control_command_file_handler = RotatingFileHandler(
        PERSISTENT_LOG_PATH + 'steuve_control_command.log', maxBytes=mb_to_bytes(80), backupCount=1)
    steuve_control_command_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    steuve_control_command_log.addHandler(steuve_control_command_file_handler)

    # Garbage collector logger
    garbage_collector_log = logging.getLogger("garbage_collector")
    garbage_collector_log.propagate = False
    garbage_collector_file_handler = RotatingFileHandler(
        RAMDISK_PATH / 'garbage_collector.log', maxBytes=mb_to_bytes(0.5), backupCount=1)
    garbage_collector_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    garbage_collector_log.addHandler(garbage_collector_file_handler)

    # tracemalloc logger
    tracemalloc_log = logging.getLogger("tracemalloc")
    tracemalloc_log.propagate = False
    tracemalloc_file_handler = RotatingFileHandler(
        RAMDISK_PATH / 'tracemalloc.log', maxBytes=mb_to_bytes(0.5), backupCount=1)
    tracemalloc_file_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    tracemalloc_log.addHandler(tracemalloc_file_handler)

    # Smarthome logger
    smarthome_log_handler = RotatingFileHandler(RAMDISK_PATH / 'smarthome.log', maxBytes=mb_to_bytes(1), backupCount=1)
    smarthome_log_handler.setFormatter(logging.Formatter(FORMAT_STR_SHORT))
    smarthome_log_handler.addFilter(functools.partial(filter_pos, "smarthome"))
    smarthome_log_handler.addFilter(RedactingFilter())
    logging.getLogger().addHandler(smarthome_log_handler)

    # SoC logger
    soc_log_handler = RotatingFileHandler(RAMDISK_PATH / 'soc.log', maxBytes=mb_to_bytes(2), backupCount=1)
    soc_log_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    soc_log_handler.addFilter(functools.partial(filter_pos, "soc"))
    soc_log_handler.addFilter(RedactingFilter())
    in_memory_log_handlers["soc"] = InMemoryLogHandler(soc_log_handler)
    in_memory_log_handlers["soc"].setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    logging.getLogger().addHandler(soc_log_handler)
    logging.getLogger().addHandler(in_memory_log_handlers["soc"])

    # Internal chargepoint logger
    internal_chargepoint_log_handler = RotatingFileHandler(RAMDISK_PATH / 'internal_chargepoint.log',
                                                           maxBytes=mb_to_bytes(1),
                                                           backupCount=1)
    internal_chargepoint_log_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    internal_chargepoint_log_handler.addFilter(functools.partial(filter_pos, "Internal Chargepoint"))
    internal_chargepoint_log_handler.addFilter(RedactingFilter())
    in_memory_log_handlers["internal_chargepoint"] = InMemoryLogHandler(internal_chargepoint_log_handler)
    in_memory_log_handlers["internal_chargepoint"].setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    logging.getLogger().addHandler(internal_chargepoint_log_handler)
    logging.getLogger().addHandler(in_memory_log_handlers["internal_chargepoint"])

    # urllib3 logger
    urllib3_log = logging.getLogger("urllib3.connectionpool")
    urllib3_log.propagate = True
    urllib3_file_handler = RotatingFileHandler(RAMDISK_PATH / 'soc.log', maxBytes=mb_to_bytes(2), backupCount=1)
    urllib3_file_handler.setFormatter(logging.Formatter(FORMAT_STR_DETAILED))
    urllib3_file_handler.addFilter(RedactingFilter())
    urllib3_file_handler.addFilter(functools.partial(filter_pos, "soc"))
    urllib3_log.addHandler(urllib3_file_handler)

    logging.getLogger("pymodbus").setLevel(logging.WARNING)
    logging.getLogger("uModbus").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)

    thread_errors_path = RAMDISK_PATH / "thread_errors.log"
    with thread_errors_path.open("w") as f:
        f.write("")

    def threading_excepthook(args):
        if thread_errors_path.exists() and thread_errors_path.stat().st_size > 10_000:
            with thread_errors_path.open("w") as f:
                f.write("")
        with open(thread_errors_path, "a") as f:
            f.write("Uncaught exception in thread:\n")
            f.write(f"Type: {args.exc_type}\n")
            f.write(redact_sensitive_info(f"Value: {args.exc_value}\n"))
            import traceback
            f.write(redact_sensitive_info("".join(traceback.format_tb(args.exc_traceback))))
    threading.excepthook = threading_excepthook

    def handle_unhandled_exception(exc_type, exc_value, exc_traceback):
        if thread_errors_path.exists() and thread_errors_path.stat().st_size > 10_000:
            with thread_errors_path.open("w") as f:
                f.write("")
        with open(thread_errors_path, "a") as f:
            f.write("Uncaught exception:\n")
            f.write(f"Type: {exc_type}\n")
            f.write(redact_sensitive_info(f"Value: {exc_value}\n"))
            import traceback
            f.write(redact_sensitive_info("".join(traceback.format_tb(exc_traceback))))
    sys.excepthook = handle_unhandled_exception


log = logging.getLogger(__name__)


class ModifyLoglevelContext:
    def __init__(self, logger: logging.Logger, new_loglevel: int):
        self.logger = logger
        self.new_loglevel = new_loglevel

    def __enter__(self):
        self.previous_loglevel = self.logger.level
        self.logger.setLevel(self.new_loglevel)

    def __exit__(self, exception_type, exception, exception_traceback) -> typing_extensions.Literal[False]:
        self.logger.setLevel(self.previous_loglevel)
        # no exception handling
        return False
