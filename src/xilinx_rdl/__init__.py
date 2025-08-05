"""Xilinx RDL - Parse Xilinx Technical Reference Manuals and generate SystemRDL."""

__version__ = "0.1.0"

from .core.models import BitField, Register, Peripheral, SoC

__all__ = ["BitField", "Register", "Peripheral", "SoC"]