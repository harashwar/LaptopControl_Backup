"""Secure Windows File Manager module for Phase 7."""

from agent.file_manager.file_access_policy import FileAccessPolicy, FileSecurityError
from agent.file_manager.file_manager import FileManager
from agent.file_manager.file_operations import FileOperations
from agent.file_manager.file_service import FileService
from agent.file_manager.file_transfer_manager import FileTransferManager

__all__ = [
    "FileAccessPolicy",
    "FileManager",
    "FileOperations",
    "FileSecurityError",
    "FileService",
    "FileTransferManager",
]
