# Contributing to xilinx-rdl

## Quick Start

```bash
# Set up development environment (one-time)
source sourceme

# Pre-commit hooks are now installed and will run automatically!
# Just commit normally:
git add .
git commit -m "Your message"
```

## Development Workflow

### 1. Setup (One-time)
```bash
source sourceme
```

This will:
- Create/activate a Python virtual environment
- Install all dependencies
- Set up pre-commit hooks
- Configure useful aliases

### 2. Daily Development
```bash
# Activate environment
source sourceme

# Available aliases:
lint        # Run all linters on all files
format      # Auto-format code with Black and Ruff
test        # Run tests
validate    # Validate generated RDL files
build-rdl   # Build all RDL files in parallel
```

### 3. Before Committing
Pre-commit hooks run automatically when you commit! They will:
- Fix trailing whitespace
- Fix end-of-file issues
- Format code with Black
- Lint with Ruff
- Check for large files
- Check for merge conflicts

If any issues are found, they'll be fixed automatically (when possible) or you'll get clear error messages.

## Code Quality Tools

### Automatic (via pre-commit)
- **Black** - Code formatting (100 char line length)
- **Ruff** - Fast linting (replaces flake8, isort, etc.)
- **File fixes** - Trailing spaces, EOF, line endings

### Manual Tools
- **MyPy** - Type checking: `mypy src/`
- **Pytest** - Testing: `test` or `pytest tests/`
- **Coverage** - Test coverage: `test-cov`

## Philosophy

1. **Automation first**: Pre-commit handles most issues automatically
2. **Fast feedback**: Ruff is much faster than traditional linters
3. **Gradual typing**: Type hints encouraged but not required everywhere
4. **Practical limits**: 100 char lines for better readability

## Type Hints

Type hints are encouraged for:
- Public API functions
- Complex data structures
- Non-obvious parameters

Example:
```python
from typing import List, Dict, Optional

def parse_registers(
    pdf_path: str,
    peripheral_filter: Optional[List[str]] = None
) -> Dict[str, List[Register]]:
    """Parse registers from PDF."""
    ...
```

## Testing

Write tests for:
- New features
- Bug fixes
- Complex logic

Run tests:
```bash
test          # Run all tests
test-cov      # Run with coverage report
```

## Troubleshooting

### Pre-commit issues
```bash
# Run manually on all files
pre-commit run --all-files

# Skip hooks temporarily (use sparingly!)
git commit --no-verify

# Update hooks to latest versions
pre-commit autoupdate
```

### Format/Lint issues
```bash
# Auto-fix most issues
format

# Or use pre-commit
lint
```
