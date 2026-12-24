"""Fallbacks only for dictated application names, never for typed messages."""
from .catalog import normalize

# Exact speech-recognition alternatives mapped to the launcher display name.
# Keep this curated; opening an app still requires explicit approval.
SPEECH_ALIASES = {normalize(key): value for key, value in {
    "stim": "steam",
    "es tim": "steam",
    "ting": "steam",
    "sean": "steam",
    "sting": "steam",
    "clon hero": "clone hero",
    "clon jiro": "clone hero",
    "clon giro": "clone hero",
    "vez cot": "vscode",
    "vi es cot": "vscode",
    "epic games": "epic-games-launcher",
    "si row blanca": "heroic-games-launcher",
    "hoy gym launch": "heroic-games-launcher",
    "resident evil": "resident-evil-revelation",
    "resident evil rabelais jeans": "resident-evil-revelation",
    "bayoneta": "bayonetta",
    "plantas versus zombis": "plants-vs-zombies",
    "su náutica": "subnautica",
    "terminal kitty": "kitty",
    "alice magnet retornos": "alice-madness-returns",
    "bray": "brave",
    "navegador de archivos": "dolphin",
    "carpeta proyectos": "dolphin",
    "crm": "chrome",
    "crom": "chrome",
    "crome": "chrome",
}.items()}
