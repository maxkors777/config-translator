#!/usr/bin/env python3
"""Инструмент командной строки: учебный конфигурационный язык -> XML (вариант №13).

Использование:
    python config_lang.py --output result.xml < input.conf
"""
import argparse
import copy
import re
import sys
import xml.etree.ElementTree as ET


class ConfigSyntaxError(Exception):
    """Синтаксическая или семантическая ошибка во входном тексте."""

    def __init__(self, message, line, col):
        super().__init__(f"{message} (строка {line}, столбец {col})")
        self.message = message
        self.line = line
        self.col = col


NUMBER_RE = re.compile(r"[+-]?\d+\.?\d*[eE][+-]?\d+")
NAME_RE = re.compile(r"[a-zA-Z][_a-zA-Z0-9]*")


class Token:
    def __init__(self, kind, value, line, col):
        self.kind, self.value, self.line, self.col = kind, value, line, col


def tokenize(text):
    """Разбивает текст на токены; многострочные комментарии { ... } пропускаются."""
    tokens = []
    i, line, col = 0, 1, 1
    n = len(text)

    def advance(count):
        nonlocal i, line, col
        for _ in range(count):
            if text[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = text[i]
        if ch.isspace():
            advance(1)
        elif ch == "{":
            start_line, start_col = line, col
            end = text.find("}", i)
            if end == -1:
                raise ConfigSyntaxError("Незакрытый комментарий '{'", start_line, start_col)
            advance(end - i + 1)
        elif ch == "}":
            raise ConfigSyntaxError("Лишняя закрывающая скобка '}'", line, col)
        elif ch.isdigit() or ch in "+-":
            m = NUMBER_RE.match(text, i)
            if not m:
                raise ConfigSyntaxError(
                    "Некорректное число (ожидается формат [+-]?\\d+\\.?\\d*[eE][+-]?\\d+)",
                    line, col)
            tokens.append(Token("NUMBER", m.group(), line, col))
            advance(len(m.group()))
        elif ch.isalpha() and ch.isascii():
            m = NAME_RE.match(text, i)
            tokens.append(Token("NAME", m.group(), line, col))
            advance(len(m.group()))
        elif text.startswith("=>", i):
            tokens.append(Token("=>", "=>", line, col))
            advance(2)
        elif ch in "[];:(),|":
            tokens.append(Token(ch, ch, line, col))
            advance(1)
        else:
            raise ConfigSyntaxError(f"Недопустимый символ {ch!r}", line, col)
    tokens.append(Token("EOF", "", line, col))
    return tokens


class Parser:
    """Рекурсивный спуск. Значения: ('number', str) | ('array', [..]) | ('table', [(имя, знач)])."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0
        self.constants = {}  # константы, вычисляемые на этапе трансляции

    @property
    def cur(self):
        return self.tokens[self.pos]

    def error(self, message, token=None):
        t = token or self.cur
        raise ConfigSyntaxError(message, t.line, t.col)

    def expect(self, kind, what=None):
        if self.cur.kind != kind:
            found = "конец ввода" if self.cur.kind == "EOF" else repr(self.cur.value)
            self.error(f"Ожидалось {what or repr(kind)}, найдено {found}")
        tok = self.cur
        self.pos += 1
        return tok

    def parse_program(self):
        """program = { имя ':' значение ';' }"""
        while self.cur.kind != "EOF":
            name_tok = self.expect("NAME", "имя константы")
            self.expect(":")
            value = self.parse_value()
            self.expect(";")
            if name_tok.value in self.constants:
                self.error(f"Константа '{name_tok.value}' уже объявлена", name_tok)
            self.constants[name_tok.value] = value
        return list(self.constants.items())

    def parse_value(self):
        tok = self.cur
        if tok.kind == "NUMBER":
            self.pos += 1
            return ("number", tok.value)
        if tok.kind == "[":
            return self.parse_array()
        if tok.kind == "NAME" and tok.value == "table":
            return self.parse_table()
        if tok.kind == "|":
            return self.parse_const_eval()
        found = "конец ввода" if tok.kind == "EOF" else repr(tok.value)
        self.error(f"Ожидалось значение (число, массив, словарь или |имя|), найдено {found}")

    def parse_array(self):
        self.expect("[")
        items = []
        while self.cur.kind != "]":
            items.append(self.parse_value())
            if self.cur.kind == ";":
                self.pos += 1
            elif self.cur.kind != "]":
                self.error("Ожидалось ';' или ']' в массиве")
        self.expect("]")
        return ("array", items)

    def parse_table(self):
        self.expect("NAME")  # 'table'
        self.expect("(")
        entries, seen = [], set()
        while self.cur.kind != ")":
            key = self.expect("NAME", "имя ключа словаря")
            if key.value in seen:
                self.error(f"Повторяющийся ключ '{key.value}' в словаре", key)
            seen.add(key.value)
            self.expect("=>")
            entries.append((key.value, self.parse_value()))
            if self.cur.kind == ",":
                self.pos += 1
            elif self.cur.kind != ")":
                self.error("Ожидалось ',' или ')' в словаре")
        self.expect(")")
        return ("table", entries)

    def parse_const_eval(self):
        """|имя| — подстановка значения ранее объявленной константы."""
        self.expect("|")
        name = self.expect("NAME", "имя константы")
        self.expect("|")
        if name.value not in self.constants:
            self.error(f"Константа '{name.value}' не объявлена", name)
        return copy.deepcopy(self.constants[name.value])


def value_to_xml(value, parent):
    kind, data = value
    if kind == "number":
        ET.SubElement(parent, "number").text = data
    elif kind == "array":
        arr = ET.SubElement(parent, "array")
        for item in data:
            value_to_xml(item, arr)
    else:
        tbl = ET.SubElement(parent, "table")
        for key, item in data:
            entry = ET.SubElement(tbl, "entry", name=key)
            value_to_xml(item, entry)


def translate(text):
    """Преобразует текст на учебном языке в строку XML."""
    declarations = Parser(tokenize(text)).parse_program()
    root = ET.Element("config")
    for name, value in declarations:
        const = ET.SubElement(root, "constant", name=name)
        value_to_xml(value, const)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=False)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Преобразует учебный конфигурационный язык (stdin) в XML (файл).")
    ap.add_argument("-o", "--output", required=True, help="путь к выходному XML-файлу")
    args = ap.parse_args(argv)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    text = sys.stdin.read()
    try:
        xml = translate(text)
    except ConfigSyntaxError as e:
        print(f"Синтаксическая ошибка: {e}", file=sys.stderr)
        return 1
    with open(args.output, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
