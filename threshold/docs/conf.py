# Configuration file for the Sphinx documentation builder.

project = 'THRESHOLD'
copyright = '2026, the THRESHOLD contributors'
author = 'THRESHOLD contributors'

extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.napoleon',
    'sphinx.ext.viewcode',
]

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store', 'history']

html_theme = 'alabaster'
html_static_path = []
