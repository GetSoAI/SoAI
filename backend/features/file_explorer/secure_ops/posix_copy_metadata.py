"""SoAI - Descriptor-bound directory metadata copying [backend/features/file_explorer/secure_ops/posix_copy_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
import stat
import sys

__all__ = ("copy_directory_metadata",)


def copy_directory_metadata(source: int, destination: int) -> None:
    information = os.fstat(source)
    os.utime(destination, ns=(information.st_atime_ns, information.st_mtime_ns))
    if sys.platform == "linux":
        try:
            attributes = os.listxattr(source)
        except OSError as exception:
            if exception.errno not in (errno.ENOTSUP, errno.ENODATA, errno.EINVAL):
                raise
            attributes = []
        for attribute in attributes:
            try:
                os.setxattr(destination, attribute, os.getxattr(source, attribute))
            except OSError as exception:
                if exception.errno not in (
                    errno.EPERM,
                    errno.ENOTSUP,
                    errno.ENODATA,
                    errno.EINVAL,
                    errno.EACCES,
                ):
                    raise
    os.fchmod(destination, stat.S_IMODE(information.st_mode))
    if sys.platform == "darwin":
        os.fchflags(destination, information.st_flags)
