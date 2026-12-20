"""MEMORIA: memoria local, privada y explicable para agentes de IA."""

from memoria.privacy import PrivacyError, PrivacyFilter
from memoria.store import Memory, MemoryStore, SearchResult

__all__ = ["Memory", "MemoryStore", "PrivacyError", "PrivacyFilter", "SearchResult"]
__version__ = "0.1.0"
