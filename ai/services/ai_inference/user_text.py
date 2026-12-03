from unicodedata import category


def has_user_text(value: str) -> bool:
    """Check for content without stripping formatting from a real answer."""
    return '\x00' not in value and any(not char.isspace() and category(char) != 'Cf' for char in value)
