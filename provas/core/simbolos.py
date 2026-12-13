"""Símbolos de fontes antigas (Symbol, Wingdings) que o PDF entrega como caracteres da área de uso privado.

O Word grava letras gregas e sinais matemáticos com a fonte Symbol; o PDF guarda o código dela deslocado para
U+F000 (θ vira U+F071, ≤ vira U+F0A3, ± vira U+F0B1). Sem tradução o enunciado fica com um quadradinho no lugar do
sinal, e `≤` x `≥` (ou "k Ω" x "k") deixa de fazer sentido. A tabela abaixo é a codificação padrão da fonte Symbol
da Adobe; os poucos códigos em que Wingdings é muito mais comum que o glifo de Symbol (setas, marcadores,
visto) usam o de Wingdings. O que não está na tabela continua como está: a questão fica marcada para revisão
(ver `residuos`).
"""
import re

BASE = 0xF000

_SYMBOL = {
    # pontuação e operadores
    0x20: " ", 0x21: "!", 0x22: "∀", 0x23: "#", 0x24: "∃", 0x25: "%", 0x26: "&", 0x27: "∋", 0x28: "(", 0x29: ")",
    0x2A: "∗", 0x2B: "+", 0x2C: ",", 0x2D: "−", 0x2E: ".", 0x2F: "/", 0x3A: ":", 0x3B: ";", 0x3C: "<",
    0x3D: "=", 0x3E: ">", 0x3F: "?", 0x40: "≅", 0x5B: "[", 0x5C: "∴", 0x5D: "]", 0x5E: "⊥", 0x5F: "_",
    0x7B: "{", 0x7C: "|", 0x7D: "}", 0x7E: "∼",
    # letras gregas maiúsculas
    0x41: "Α", 0x42: "Β", 0x43: "Χ", 0x44: "Δ", 0x45: "Ε", 0x46: "Φ", 0x47: "Γ", 0x48: "Η", 0x49: "Ι",
    0x4A: "ϑ", 0x4B: "Κ", 0x4C: "Λ", 0x4D: "Μ", 0x4E: "Ν", 0x4F: "Ο", 0x50: "Π", 0x51: "Θ", 0x52: "Ρ",
    0x53: "Σ", 0x54: "Τ", 0x55: "Υ", 0x56: "ς", 0x57: "Ω", 0x58: "Ξ", 0x59: "Ψ", 0x5A: "Ζ",
    # letras gregas minúsculas
    0x61: "α", 0x62: "β", 0x63: "χ", 0x64: "δ", 0x65: "ε", 0x66: "φ", 0x67: "γ", 0x68: "η", 0x69: "ι",
    0x6A: "ϕ", 0x6B: "κ", 0x6C: "λ", 0x6D: "µ", 0x6E: "ν", 0x6F: "ο", 0x70: "π", 0x71: "θ", 0x72: "ρ",
    0x73: "σ", 0x74: "τ", 0x75: "υ", 0x76: "ϖ", 0x77: "ω", 0x78: "ξ", 0x79: "ψ", 0x7A: "ζ",
    # sinais matemáticos (0xA0-0xFE)
    0xA1: "ϒ", 0xA2: "′", 0xA3: "≤", 0xA4: "⁄", 0xA5: "∞", 0xA6: "ƒ", 0xA7: "♣", 0xA8: "♦", 0xA9: "♥",
    0xAA: "♠", 0xAB: "↔", 0xAC: "←", 0xAD: "↑", 0xAE: "→", 0xAF: "↓", 0xB0: "°", 0xB1: "±", 0xB2: "″",
    0xB3: "≥", 0xB4: "×", 0xB5: "∝", 0xB6: "∂", 0xB7: "•", 0xB8: "÷", 0xB9: "≠", 0xBA: "≡", 0xBB: "≈",
    0xBC: "…", 0xBD: "∣", 0xBE: "—", 0xBF: "↵", 0xC0: "ℵ", 0xC1: "ℑ", 0xC2: "ℜ", 0xC3: "℘", 0xC4: "⊗",
    0xC5: "⊕", 0xC6: "∅", 0xC7: "∩", 0xC8: "∪", 0xC9: "⊃", 0xCA: "⊇", 0xCB: "⊄", 0xCC: "⊂", 0xCD: "⊆",
    0xCE: "∈", 0xCF: "∉", 0xD0: "∠", 0xD1: "∇", 0xD2: "®", 0xD3: "©", 0xD4: "™", 0xD5: "∏", 0xD6: "√",
    0xD7: "⋅", 0xD8: "¬", 0xD9: "∧", 0xDA: "∨", 0xDB: "⇔", 0xDC: "⇐", 0xDD: "⇑", 0xDE: "⇒", 0xDF: "⇓",
    0xE0: "◊", 0xE1: "〈", 0xE5: "∑", 0xF1: "〉", 0xF2: "∫",
}
# onde Wingdings é o uso real em prova (a seta de "→" lógico, marcadores e visto)
_WINGDINGS = {0xA7: "▪", 0xD8: "➢", 0xE0: "→", 0xE8: "→", 0xFB: "✗", 0xFC: "✓", 0xFE: "☑"}
# Symbol 0xBE é a "barra vertical de seta"; nos enunciados que vimos é o travessão de aposto (" — isto é, ")
TABELA = {**_SYMBOL, **_WINGDINGS}

REGEX_PRIVADO = re.compile(r"[\uf000-\uf0ff]")
REGEX_RESIDUO = re.compile(r"[\ue000-\uf8ff]")


def decodificar(texto):
    """Troca os caracteres U+F0xx de Symbol/Wingdings pelo símbolo Unicode. O resto do texto não muda."""
    if not texto or not REGEX_PRIVADO.search(texto):
        return texto
    return REGEX_PRIVADO.sub(lambda m: TABELA.get(ord(m.group(0)) - BASE, m.group(0)), texto)


def residuos(texto):
    """Caracteres de uso privado que sobraram (sem tradução na tabela): leitura incerta."""
    return REGEX_RESIDUO.findall(texto or "")
