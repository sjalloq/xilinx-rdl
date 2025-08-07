"""Register validation using PDF TOC and register summary tables."""

import re
import pickle
import hashlib
from pathlib import Path
from typing import Dict, List, Tuple, Optional, Any
import pymupdf as fitz
import logging
from dataclasses import dataclass
from ..parsers.zynq7000 import Zynq7000Parser

logger = logging.getLogger(__name__)

@dataclass
class ExpectedRegister:
    """Expected register from PDF register summary table."""
    name: str
    software_name: Optional[str]
    offset: str
    description: str
    peripheral_type: str

@dataclass 
class PeripheralValidation:
    """Validation results for a single peripheral."""
    peripheral_type: str
    expected_count: int
    actual_count: int
    expected_registers: List[ExpectedRegister]
    missing_registers: List[str]
    coverage: float

class RegisterValidator:
    """Validates register extraction against PDF expectations."""
    
    def __init__(self, trm_path: str, use_cache: bool = True):
        self.trm_path = trm_path
        self.doc = fitz.open(trm_path)
        self.parser = Zynq7000Parser(trm_path)
        self.use_cache = use_cache
        self.cache_dir = Path.home() / ".cache" / "xilinx_rdl"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
    
    def validate_all_peripherals(self, soc_model, peripheral_filter=None) -> Dict[str, PeripheralValidation]:
        """Validate all peripherals against PDF expectations."""
        logger.info("Starting comprehensive register validation...")
        
        # Step 1: Extract expected registers from PDF for each peripheral type
        expected_registers = self._extract_expected_registers()
        
        # Step 2: Get actual registers from SoC model
        actual_registers = self._extract_actual_registers(soc_model)
        
        # Filter to only validate peripherals that were actually parsed
        if peripheral_filter:
            # Only validate peripherals that were requested
            filtered_expected = {}
            for peripheral_type in peripheral_filter:
                if peripheral_type in expected_registers:
                    filtered_expected[peripheral_type] = expected_registers[peripheral_type]
            expected_registers = filtered_expected
        else:
            # Only validate peripherals that have actual data in the SoC model
            filtered_expected = {}
            for peripheral_type in actual_registers.keys():
                if peripheral_type in expected_registers:
                    filtered_expected[peripheral_type] = expected_registers[peripheral_type]
            expected_registers = filtered_expected
        
        # Step 3: Compare and generate validation results
        validation_results = {}
        
        for peripheral_type, expected_regs in expected_registers.items():
            actual_regs = actual_registers.get(peripheral_type, [])
            
            # Find missing registers
            expected_names = {reg.name for reg in expected_regs}
            actual_names = {reg.name for reg in actual_regs}
            missing_names = list(expected_names - actual_names)
            
            # Calculate coverage
            coverage = len(actual_regs) / len(expected_regs) * 100 if expected_regs else 0
            
            validation_results[peripheral_type] = PeripheralValidation(
                peripheral_type=peripheral_type,
                expected_count=len(expected_regs),
                actual_count=len(actual_regs),
                expected_registers=expected_regs,
                missing_registers=missing_names,
                coverage=coverage
            )
        
        return validation_results
    
    def _get_cache_key(self) -> str:
        """Generate a cache key based on PDF file hash."""
        hasher = hashlib.md5()
        with open(self.trm_path, 'rb') as f:
            # Read in chunks to avoid loading entire PDF into memory
            for chunk in iter(lambda: f.read(8192), b''):
                hasher.update(chunk)
        return hasher.hexdigest()
    
    def _get_cache_path(self) -> Path:
        """Get the cache file path for the current PDF."""
        cache_key = self._get_cache_key()
        trm_name = Path(self.trm_path).stem
        return self.cache_dir / f"{trm_name}_{cache_key}_expected_registers.pkl"
    
    def _load_cached_registers(self) -> Optional[Dict[str, List[ExpectedRegister]]]:
        """Load cached expected registers if available."""
        cache_path = self._get_cache_path()
        if cache_path.exists():
            try:
                with open(cache_path, 'rb') as f:
                    cached_data = pickle.load(f)
                logger.info(f"Loaded cached expected registers from {cache_path}")
                return cached_data
            except Exception as e:
                logger.warning(f"Failed to load cache from {cache_path}: {e}")
        return None
    
    def _save_cached_registers(self, expected_registers: Dict[str, List[ExpectedRegister]]):
        """Save expected registers to cache."""
        cache_path = self._get_cache_path()
        try:
            with open(cache_path, 'wb') as f:
                pickle.dump(expected_registers, f)
            logger.info(f"Saved expected registers to cache: {cache_path}")
        except Exception as e:
            logger.warning(f"Failed to save cache to {cache_path}: {e}")
    
    def _extract_expected_registers(self) -> Dict[str, List[ExpectedRegister]]:
        """Extract expected registers from PDF TOC level 4 entries between Appx. A and B."""
        
        # Try to load from cache first
        if self.use_cache:
            cached_data = self._load_cached_registers()
            if cached_data is not None:
                return cached_data
        
        logger.info("Extracting expected registers from PDF TOC...")
        
        toc = self.doc.get_toc()
        if not toc:
            raise ValueError("No TOC found in PDF")
        
        expected_registers = {}
        in_appendix_a = False
        
        for level, title, page in toc:
            # Look for Appendix A start
            if not in_appendix_a and "Appx. A" in title:
                in_appendix_a = True
                continue
            
            # Stop at Appendix B
            if in_appendix_a and "Appx. B" in title:
                break
            
            if not in_appendix_a:
                continue
            
            # Level 4 headers are individual registers
            if level == 4:
                # Extract peripheral type and register name from title
                # Format: "Register (UART) XUARTPS_CR_OFFSET"
                match = re.search(r"Register \(([A-Za-z0-9_]+)\) (.+)", title)
                if match:
                    peripheral_type = match.group(1).upper()
                    register_name = match.group(2).strip()
                    
                    # Initialize peripheral list if needed
                    if peripheral_type not in expected_registers:
                        expected_registers[peripheral_type] = []
                    
                    # Create expected register entry
                    register = ExpectedRegister(
                        name=register_name,
                        software_name=None,  # We'll get this from the actual parser if needed
                        offset="",  # Not available from TOC
                        description="",  # Not available from TOC
                        peripheral_type=peripheral_type
                    )
                    
                    expected_registers[peripheral_type].append(register)
                    
                else:
                    logger.debug(f"Could not parse register title: {title}")
        
        # Log summary
        total_expected = sum(len(regs) for regs in expected_registers.values())
        logger.info(f"Found {total_expected} expected registers across {len(expected_registers)} peripherals")
        
        for peripheral_type, registers in expected_registers.items():
            logger.debug(f"  {peripheral_type}: {len(registers)} registers")
        
        # Save to cache for future use
        if self.use_cache:
            self._save_cached_registers(expected_registers)
        
        return expected_registers
    
    
    def _extract_actual_registers(self, soc_model) -> Dict[str, List[Any]]:
        """Extract actual registers from SoC model grouped by peripheral type."""
        actual_registers = {}
        
        for regfile_name, regfile in soc_model.regfiles.items():
            actual_registers[regfile_name] = regfile.registers
        
        return actual_registers
    
    def generate_validation_report(self, validation_results: Dict[str, PeripheralValidation]) -> str:
        """Generate a comprehensive validation report."""
        report_lines = []
        report_lines.append("=" * 80)
        report_lines.append("REGISTER VALIDATION REPORT")
        report_lines.append("=" * 80)
        
        total_expected = sum(result.expected_count for result in validation_results.values())
        total_actual = sum(result.actual_count for result in validation_results.values())
        overall_coverage = total_actual / total_expected * 100 if total_expected > 0 else 0
        
        report_lines.append(f"Overall Summary:")
        report_lines.append(f"  Expected registers: {total_expected}")
        report_lines.append(f"  Actual registers:   {total_actual}")
        report_lines.append(f"  Missing registers:  {total_expected - total_actual}")  
        report_lines.append(f"  Overall coverage:   {overall_coverage:.1f}%")
        report_lines.append("")
        
        # Sort by coverage (lowest first to highlight problems)
        sorted_results = sorted(validation_results.values(), key=lambda x: x.coverage)
        
        report_lines.append("Per-Peripheral Results:")
        report_lines.append("-" * 80)
        report_lines.append(f"{'Peripheral':<35} {'Expected':<8} {'Actual':<8} {'Missing':<8} {'Coverage':<10}")
        report_lines.append("-" * 80)
        
        for result in sorted_results:
            missing = result.expected_count - result.actual_count
            report_lines.append(
                f"{result.peripheral_type:<35} {result.expected_count:<8} "
                f"{result.actual_count:<8} {missing:<8} {result.coverage:<9.1f}%"
            )
        
        # Detailed analysis for peripherals with issues
        report_lines.append("\nDetailed Analysis:")
        report_lines.append("-" * 80)
        
        for result in sorted_results:
            if result.coverage < 100:
                report_lines.append(f"\n{result.peripheral_type} ({result.coverage:.1f}% coverage):")
                report_lines.append(f"  Expected: {result.expected_count}, Actual: {result.actual_count}")
                
                if result.missing_registers:
                    report_lines.append("  Missing registers:")
                    for reg_name in result.missing_registers[:10]:  # Limit to first 10
                        report_lines.append(f"    - {reg_name}")
                    if len(result.missing_registers) > 10:
                        report_lines.append(f"    ... and {len(result.missing_registers) - 10} more")
        
        return "\n".join(report_lines)
    

def main():
    v = RegisterValidator("ug585-zynq-7000-trm.pdf")
    e = v._extract_expected_registers()
    for reg in e['SDIO']:
        print(reg)

if __name__ == "__main__":
    main()
    