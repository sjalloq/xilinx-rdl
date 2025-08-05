"""Base parser class for TRM parsing."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Dict, Any

from ..core.models import SoC


class TRMParserError(Exception):
    """Exception raised during TRM parsing."""
    pass


class BaseTRMParser(ABC):
    """Abstract base class for TRM parsers."""
    
    def __init__(self, trm_path: str):
        self.trm_path = Path(trm_path)
        if not self.trm_path.exists():
            raise TRMParserError(f"TRM file not found: {trm_path}")
    
    @abstractmethod
    def parse(self) -> SoC:
        """Parse the TRM and return a complete SoC model."""
        pass
    
    @abstractmethod
    def extract_module_summary(self) -> List[Dict[str, Any]]:
        """Extract the module summary table with all peripheral instances."""
        pass
    
    @abstractmethod
    def validate_extraction(self) -> Dict[str, Any]:
        """Validate the extraction results and return statistics."""
        pass