"""Data models for representing hardware register structures."""

from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any


@dataclass
class BitField:
    """Represents a bit field within a register."""
    
    name: str
    lsb: int  # Least significant bit position
    msb: int  # Most significant bit position  
    access: str  # Access type: 'rw', 'ro', 'wo', 'w1c', etc.
    reset_value: str
    description: str
    enums: List[Dict[str, Any]] = field(default_factory=list)
    
    @property
    def width(self) -> int:
        """Return the width of the bit field."""
        return self.msb - self.lsb + 1
    
    @property 
    def bit_range(self) -> str:
        """Return bit range in SystemRDL format."""
        if self.msb == self.lsb:
            return f"[{self.lsb}:{self.lsb}]"
        return f"[{self.msb}:{self.lsb}]"


@dataclass
class Register:
    """Represents a hardware register."""
    
    name: str  # Hardware register name (e.g., "XUARTPS_CR_OFFSET")
    software_name: Optional[str] = None  # Software name override (e.g., "CR")
    offset: int = 0  # Register offset from base address
    size: int = 32  # Register size in bits
    access: str = "rw"  # Default access type
    description: str = ""
    reset_value: Optional[str] = None
    bit_fields: List[BitField] = field(default_factory=list)
    
    @property
    def effective_name(self) -> str:
        """Return the name to use in SystemRDL (software_name if available, else cleaned name)."""
        if self.software_name:
            return self.software_name.upper()
        
        # Clean up hardware name - remove common prefixes/suffixes
        cleaned = self.name.replace("_OFFSET", "").replace("_REG", "")
        
        # Remove peripheral-specific prefixes (e.g., "XUARTPS_" -> "")
        if "_" in cleaned:
            parts = cleaned.split("_")
            if len(parts) > 1 and parts[0].endswith("PS"):
                cleaned = "_".join(parts[1:])
        
        return cleaned.upper()
    
    def add_bit_field(self, bit_field: 'BitField') -> None:
        """Add a bit field to this register."""
        self.bit_fields.append(bit_field)


@dataclass 
class RegisterFile:
    """Represents a register file (regfile) that can be instantiated multiple times."""
    
    name: str  # Regfile name (e.g., "UART", "USB", "GPIO") 
    description: str
    registers: List[Register] = field(default_factory=list)
    
    def add_register(self, register: Register) -> None:
        """Add a register to this register file."""
        self.registers.append(register)


@dataclass
class PeripheralInstance:
    """Represents an instance of a peripheral (regfile) at a specific base address."""
    
    instance_name: str  # Instance name (e.g., "UART0", "UART1")
    regfile_name: str   # Reference to the regfile (e.g., "UART")
    base_address: int   # Base address of this instance
    description: str = ""


@dataclass 
class Peripheral:
    """Legacy compatibility - represents a peripheral with its own registers."""
    
    name: str
    base_address: int
    description: str
    registers: List[Register] = field(default_factory=list)


@dataclass
class SoC:
    """Represents a complete System-on-Chip with all its peripherals."""
    
    name: str  # SoC name (e.g., "Zynq-7000")
    description: str
    regfiles: Dict[str, RegisterFile] = field(default_factory=dict)  # regfile_name -> RegisterFile
    instances: List[PeripheralInstance] = field(default_factory=list)
    
    def add_regfile(self, regfile: RegisterFile) -> None:
        """Add a register file definition."""
        self.regfiles[regfile.name] = regfile
    
    def add_instance(self, instance: PeripheralInstance) -> None:
        """Add a peripheral instance."""
        self.instances.append(instance)
    
    def get_regfile(self, name: str) -> Optional[RegisterFile]:
        """Get a register file by name."""
        return self.regfiles.get(name)