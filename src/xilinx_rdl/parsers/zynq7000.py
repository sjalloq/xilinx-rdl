"""Zynq-7000 TRM parser implementation."""

import re
from typing import List, Dict, Any, Optional, Tuple
import pymupdf as fitz

from .base import BaseTRMParser, TRMParserError
from ..core.models import SoC, RegisterFile, Register, BitField, PeripheralInstance


class Zynq7000Parser(BaseTRMParser):
    """Parser for Zynq-7000 Technical Reference Manual (PDF format)."""
    
    def __init__(self, trm_path: str):
        super().__init__(trm_path)
        self.doc = fitz.open(str(self.trm_path))
        
        # Page locations (0-indexed for PyMuPDF)
        self.module_summary_page = 830  # Module Summary table location
        self.appendix_a_start = 1850    # Start of Appendix A register definitions
        
        # Compile regex patterns for table detection
        self._compile_patterns()
    
    def _compile_patterns(self) -> None:
        """Compile regex patterns for efficient table detection."""
        # Register table header patterns
        self.table_header_patterns = [
            re.compile(r'Bit\s+.*Field\s+Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Field\s+.*Type\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Register\s+Name\s+.*Offset\s+.*Access\s+.*Description', re.IGNORECASE),
            re.compile(r'Offset\s+.*Register\s+Name\s+.*Description', re.IGNORECASE)
        ]
        
        # Bit range patterns
        self.bit_range_pattern = re.compile(r'(\d+)(?:[:]\s*(\d+))?')
        self.offset_pattern = re.compile(r'0x[0-9A-Fa-f]{4,8}')
    
    def parse(self) -> SoC:
        """Parse the complete Zynq-7000 TRM and return SoC model."""
        print("Parsing Zynq-7000 TRM...")
        
        # Create SoC model
        soc = SoC(
            name="Zynq-7000",
            description="Xilinx Zynq-7000 All Programmable SoC"
        )
        
        # Step 1: Extract module summary to get all peripheral instances
        modules = self.extract_module_summary()
        print(f"Found {len(modules)} peripheral instances in Module Summary")
        
        # Step 2: Group modules by peripheral type to create regfiles
        regfile_groups = self._group_modules_by_type(modules)
        
        # Step 3: Extract register definitions for each peripheral type
        for peripheral_type, instances in regfile_groups.items():
            print(f"\\nExtracting registers for {peripheral_type}...")
            
            # Create regfile for this peripheral type
            regfile = RegisterFile(
                name=peripheral_type.upper(),
                description=f"{peripheral_type} register definitions"
            )
            
            # Extract registers (use first instance to get register structure)
            registers = self._extract_peripheral_registers(peripheral_type, instances[0])
            
            if registers:
                for register in registers:
                    regfile.add_register(register)
                
                # Add regfile to SoC
                soc.add_regfile(regfile)
                print(f"  Added regfile '{regfile.name}' with {len(registers)} registers")
                
                # Add all instances for this peripheral type
                for instance_info in instances:
                    # Validate and parse base address
                    addr_str = instance_info['starting_address']
                    try:
                        if addr_str.startswith('0x'):
                            base_address = int(addr_str, 16)
                        else:
                            print(f"    Warning: Invalid address format '{addr_str}' for {instance_info['instance_name']}, skipping")
                            continue
                    except ValueError:
                        print(f"    Warning: Could not parse address '{addr_str}' for {instance_info['instance_name']}, skipping")
                        continue
                    
                    instance = PeripheralInstance(
                        instance_name=instance_info['instance_name'],
                        regfile_name=regfile.name,
                        base_address=base_address,
                        description=instance_info['description']
                    )
                    soc.add_instance(instance)
            else:
                print(f"  No registers found for {peripheral_type}")
        
        return soc
    
    def extract_module_summary(self) -> List[Dict[str, Any]]:
        """Extract the Module Summary table to get all peripheral instances."""
        print(f"Extracting Module Summary from page {self.module_summary_page}...")
        
        modules = []
        
        # Module Summary spans multiple pages, search around the target page
        for search_page in range(self.module_summary_page - 2, self.module_summary_page + 5):
            if search_page < 0 or search_page >= len(self.doc):
                continue
            
            page = self.doc[search_page]
            tables = list(page.find_tables())
            
            for table in tables:
                table_data = table.extract()
                
                # Look for Module Summary table format
                if (table_data and len(table_data[0]) >= 3 and 
                    ('Module Name' in str(table_data[0]) or 'Module' in str(table_data[0])) and 
                    ('Type' in str(table_data[0]) or 'Address' in str(table_data[0]))):
                    
                    print(f"  Found Module Summary table on page {search_page} with {len(table_data)} rows")
                    
                    # Extract module rows (skip header and footer)
                    for row in table_data[1:]:
                        if (row[0] and row[0].strip() and 
                            not row[0].strip().startswith('50') and  # Skip footer
                            not row[0].strip().startswith('Total') and
                            len(row[0].strip()) > 2):  # Valid module name
                            
                            # Handle different table formats - the actual format appears to be:
                            # Name, Type, Address, Description
                            if len(row) >= 4:  # Full format: Name, Type, Address, Description
                                module_name = ' '.join(row[0].replace('\\n', ' ').strip().split())
                                module_type = row[1].replace('\\n', ' ').strip()
                                starting_address = row[2].strip()  # Address is in column 2
                                description = row[3].replace('\\n', ' ').strip()
                                register_count = 'Unknown'
                            elif len(row) >= 3:  # Simplified format: Name, Type, Address
                                module_name = ' '.join(row[0].replace('\\n', ' ').strip().split())
                                module_type = row[1].replace('\\n', ' ').strip()
                                starting_address = row[2].strip()
                                description = f"{module_name} - {module_type}"
                                register_count = 'Unknown'
                            else:
                                continue  # Skip invalid rows
                            
                            # Generate instance name and peripheral type
                            instance_name, peripheral_type = self._parse_module_names(module_name, module_type)
                            
                            module = {
                                'name': module_name,
                                'instance_name': instance_name,
                                'peripheral_type': peripheral_type,
                                'type': module_type,
                                'register_count': register_count,
                                'starting_address': starting_address,
                                'description': description
                            }
                            
                            # Avoid duplicates across pages
                            if not any(m['name'] == module['name'] for m in modules):
                                modules.append(module)
        
        print(f"Total modules extracted: {len(modules)}")
        return modules
    
    def _parse_module_names(self, module_name: str, module_type: str) -> Tuple[str, str]:
        """Parse module name and type to generate proper instance and peripheral type names."""
        # Handle common patterns
        name_lower = module_name.lower()
        type_lower = module_type.lower()
        
        # Extract instance numbers and base names
        if 'uart' in name_lower:
            if 'uart0' in name_lower:
                return 'UART0', 'UART'
            elif 'uart1' in name_lower:
                return 'UART1', 'UART'
            else:
                return 'UART', 'UART'
        
        elif 'usb' in name_lower:
            if 'usb0' in name_lower:
                return 'USB0', 'USB'
            elif 'usb1' in name_lower:
                return 'USB1', 'USB'
            else:
                return 'USB', 'USB'
        
        elif 'ttc' in name_lower:
            if 'ttc0' in name_lower:
                return 'TTC0', 'TTC'
            elif 'ttc1' in name_lower:
                return 'TTC1', 'TTC'
            else:
                return 'TTC', 'TTC'
        
        elif 'gem' in name_lower:
            if 'gem0' in name_lower:
                return 'GEM0', 'GEM'
            elif 'gem1' in name_lower:
                return 'GEM1', 'GEM'
            else:
                return 'GEM', 'GEM'
        
        elif 'spi' in name_lower:
            if 'spi0' in name_lower:
                return 'SPI0', 'SPI'
            elif 'spi1' in name_lower:
                return 'SPI1', 'SPI'
            else:
                return 'SPI', 'SPI'
        
        elif 'i2c' in name_lower:
            if 'i2c0' in name_lower:
                return 'I2C0', 'I2C'
            elif 'i2c1' in name_lower:
                return 'I2C1', 'I2C'
            else:
                return 'I2C', 'I2C'
        
        elif 'gpio' in name_lower:
            return 'GPIO', 'GPIO'
        
        elif 'can' in name_lower:
            if 'can0' in name_lower:
                return 'CAN0', 'CAN'
            elif 'can1' in name_lower:
                return 'CAN1', 'CAN'
            else:
                return 'CAN', 'CAN'
        
        # Default: use module name as both instance and type
        clean_name = module_name.upper().replace(' ', '_')
        return clean_name, clean_name
    
    def _group_modules_by_type(self, modules: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Group modules by peripheral type."""
        groups = {}
        
        for module in modules:
            peripheral_type = module['peripheral_type']
            if peripheral_type not in groups:
                groups[peripheral_type] = []
            groups[peripheral_type].append(module)
        
        return groups
    
    def _extract_peripheral_registers(self, peripheral_type: str, instance_info: Dict[str, Any]) -> List[Register]:
        """Extract registers for a specific peripheral type."""
        # Use specialized extractors for peripherals we know work
        if peripheral_type == 'UART':
            return self._extract_uart_registers()
        elif peripheral_type == 'USB':
            return self._extract_usb_registers()
        else:
            # Use generic extractor for other peripherals
            return self._extract_generic_registers(peripheral_type, instance_info)
    
    def _extract_uart_registers(self) -> List[Register]:
        """Extract UART registers with full bit field support (proven working method)."""
        print("  Using specialized UART extractor...")
        
        registers = []
        uart_pages = [1850, 1851]  # Known UART register table pages
        
        # Extract register summary tables
        for page_num in uart_pages:
            page = self.doc[page_num]
            tables = list(page.find_tables())
            
            for table in tables:
                table_data = table.extract()
                
                # Look for 6-column register summary table
                if (table_data and len(table_data[0]) == 6 and 
                    'Register Name' in str(table_data[0]) and 'Address' in str(table_data[0])):
                    
                    # Extract register rows (skip header)
                    for row in table_data[1:]:
                        if row[0] and row[0].strip():
                            register = Register(
                                name=row[0].replace('\\n', '').strip(),
                                offset=int(row[1], 16) if row[1].startswith('0x') else 0,
                                size=32,  # Default size
                                access=row[3].lower() if len(row) > 3 else 'rw',
                                description=row[5].replace('\\n', ' ').strip() if len(row) > 5 else '',
                                reset_value=row[4] if len(row) > 4 else None
                            )
                            registers.append(register)
        
        # Extract bit fields for each register
        bit_fields_map = self._extract_uart_bit_fields()
        
        # Associate bit fields with registers
        for register in registers:
            if register.name in bit_fields_map:
                register.bit_fields = bit_fields_map[register.name]
        
        return registers
    
    def _extract_uart_bit_fields(self) -> Dict[str, List[BitField]]:
        """Extract UART bit field definitions."""
        bit_fields = {}
        
        # Search known UART bit field pages
        for page_num in range(1852, 1870):
            if page_num >= len(self.doc):
                break
                
            page = self.doc[page_num]
            text = page.get_text()
            
            # Find register name from page headers
            register_name = self._find_register_name_on_page(text)
            
            # Look for bit field tables
            tables = list(page.find_tables())
            for table in tables:
                table_data = table.extract()
                
                # Check if this is a bit field table
                if (table_data and len(table_data[0]) >= 5 and 
                    'Field Name' in str(table_data[0]) and 'Bits' in str(table_data[0]) and
                    'Type' in str(table_data[0])):
                    
                    fields = []
                    for row in table_data[1:]:
                        if len(row) >= 5 and row[0] and row[0].strip():
                            # Parse bit field
                            field_name = row[0].replace('\\n', ' ').strip()
                            bits_str = row[1].strip()
                            field_type = row[2].strip()
                            reset_value = row[3].strip()
                            description = row[4].replace('\\n', ' ').strip()
                            
                            # Parse bit range
                            lsb, msb = self._parse_bit_range_string(bits_str)
                            
                            if lsb is not None and msb is not None:
                                bit_field = BitField(
                                    name=self._clean_field_name(field_name),
                                    lsb=lsb,
                                    msb=msb,
                                    access=self._convert_access_type(field_type),
                                    reset_value=reset_value,
                                    description=description
                                )
                                fields.append(bit_field)
                    
                    if fields and register_name:
                        bit_fields[register_name] = fields
                        break
        
        return bit_fields
    
    def _extract_usb_registers(self) -> List[Register]:
        """Extract USB registers (known working from legacy implementation)."""
        print("  Using specialized USB extractor...")
        
        registers = []
        usb_pages = [1871, 1872, 1873]  # Known USB register table pages
        
        for page_num in usb_pages:
            if page_num >= len(self.doc):
                continue
                
            page = self.doc[page_num]
            tables = list(page.find_tables())
            
            for table in tables:
                table_data = table.extract()
                
                # Look for USB register summary table
                if (table_data and len(table_data[0]) >= 3):
                    for row in table_data[1:]:  # Skip header
                        if row[0] and row[0].strip() and len(row) >= 2:
                            register = Register(
                                name=row[0].replace('\\n', '').strip(),
                                offset=int(row[1], 16) if row[1].startswith('0x') else 0,
                                size=32,
                                access='rw',  # Default
                                description=row[2].replace('\\n', ' ').strip() if len(row) > 2 else ''
                            )
                            registers.append(register)
        
        return registers
    
    def _extract_generic_registers(self, peripheral_type: str, instance_info: Dict[str, Any]) -> List[Register]:
        """Generic register extractor for other peripheral types."""
        print(f"  Using generic extractor for {peripheral_type}...")
        
        # For now, return empty list - will implement as needed
        # This is where we'd add more specialized extractors
        return []
    
    def _find_register_name_on_page(self, text: str) -> Optional[str]:
        """Find register name from page headers."""
        lines = text.split('\\n')
        
        for line in lines:
            if 'Register (UART)' in line and 'XUARTPS_' in line:
                match = re.search(r'XUARTPS_\\w+_OFFSET', line)
                if match:
                    return match.group()
        
        return None
    
    def _parse_bit_range_string(self, bits_str: str) -> Tuple[Optional[int], Optional[int]]:
        """Parse bit range string like '31:24' or '5' into (lsb, msb)."""
        if ':' in bits_str:
            parts = bits_str.split(':')
            try:
                msb = int(parts[0])
                lsb = int(parts[1])
                return lsb, msb
            except ValueError:
                return None, None
        else:
            try:
                bit = int(bits_str)
                return bit, bit
            except ValueError:
                return None, None
    
    def _clean_field_name(self, field_name: str) -> str:
        """Clean field name for SystemRDL compatibility."""
        # Remove prefixes and clean up
        name = field_name.replace('XUARTPS_CR_', '').replace('XUARTPS_MR_', '').replace('XUARTPS_', '')
        
        # Extract name from parentheses if present
        if '(' in name and ')' in name:
            match = re.search(r'\\(([^)]+)\\)', name)
            if match:
                name = match.group(1)
        
        # Clean up spaces and return uppercase
        name = name.replace(' ', '_').upper()
        
        # Handle reserved fields
        if name.lower() == 'reserved':
            return 'RESERVED'
        
        return name
    
    def _convert_access_type(self, access: str) -> str:
        """Convert TRM access type to standard access type."""
        access_map = {
            'rw': 'rw',
            'ro': 'ro',
            'wo': 'wo',
            'wtc': 'rw',  # Write to clear
            'w1c': 'rw',  # Write 1 to clear
            'mixed': 'rw'
        }
        return access_map.get(access.lower(), 'rw')
    
    def validate_extraction(self) -> Dict[str, Any]:
        """Validate extraction results."""
        soc = self.parse()
        
        total_regfiles = len(soc.regfiles)
        total_instances = len(soc.instances)
        total_registers = sum(len(regfile.registers) for regfile in soc.regfiles.values())
        
        return {
            'total_regfiles': total_regfiles,
            'total_instances': total_instances,
            'total_registers': total_registers,
            'target_instances': 50,  # From TRM: "50 modules"
            'target_registers': 2040,  # From TRM: "2040 registers"
            'instances_coverage': total_instances / 50 * 100,
            'registers_coverage': total_registers / 2040 * 100 if total_registers > 0 else 0
        }