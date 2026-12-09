#!/usr/bin/env python3
"""Учебный конфигурационный язык -> XML (вариант №13).

Использование:
    python config_lang.py --output result.xml < input.conf

Объявления констант (имя: значение;) нужны только на этапе трансляции
и в выходной файл не попадают. В XML выводятся лишь значения,
записанные на верхнем уровне как выражения, например |имя|;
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
NUMBER_HINT = "Некорректное число (нужен формат 1.5e3, экспонента обязательна)"


class Token:
    def __init__(self, kind, value, line, col):
        self.kind = kind
        self.value = value
        self.line = line
        self.col = col


def tokenize(text):
    """Разбивает текст на токены, комментарии { ... } пропускаются."""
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
            end = text.find("}", i)
            if end == -1:
                raise ConfigSyntaxError("Незакрытый комментарий '{'",
                                        line, col)
            advance(end - i + 1)
        elif ch == "}":
            raise ConfigSyntaxError("Лишняя скобка '}'", line, col)
        elif ch.isdigit() or ch in "+-":
            m = NUMBER_RE.match(text, i)
            if not m:
                raise ConfigSyntaxError(NUMBER_HINT, line, col)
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
            raise ConfigSyntaxError(f"Недопустимый символ {ch!r}",
                                    line, col)
    tokens.append(Token("EOF", "", line, col))
    return tokens


class Parser:
    """Рекурсивный спуск.

    Значения: ('number', str) | ('array', [..]) | ('table', [(имя, зн.)]).
    """

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0
        self.constants = {}  # константы этапа трансляции
        self.outputs = []    # значения, попадающие в выходной файл

    @property
    def cur(self):
        return self.tokens[self.pos]

    def peek(self):
        return self.tokens[min(self.pos + 1, len(self.tokens) - 1)]

    def error(self, message, token=None):
        t = token or self.cur
        raise ConfigSyntaxError(message, t.line, t.col)

    def expect(self, kind, what=None):
        if self.cur.kind != kind:
            self.error(f"Ожидалось {what or repr(kind)}, "
                       f"найдено {self.describe()}")
        tok = self.cur
        self.pos += 1
        return tok

    def describe(self):
        if self.cur.kind == "EOF":
            return "конец ввода"
        return repr(self.cur.value)

    def parse_program(self):
        """program = { объявление | выражение }, каждое заканчивается ';'.

        объявление = имя ':' значение   (в вывод не попадает)
        выражение  = значение           (попадает в вывод)
        """
        while self.cur.kind != "EOF":
            if self.cur.kind == "NAME" and self.peek().kind == ":":
                self.parse_declaration()
            else:
                self.outputs.append(self.parse_value())
                self.expect(";")
        return self.outputs

    def parse_declaration(self):
        name = self.expect("NAME", "имя константы")
        self.expect(":")
        value = self.parse_value()
        self.expect(";")
        if name.value in self.constants:
            self.error(f"Константа '{name.value}' уже объявлена", name)
        self.constants[name.value] = value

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
        self.error("Ожидалось значение (число, массив, словарь "
                   f"или |имя|), найдено {self.describe()}")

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
        self.expect("NAME")  # слово 'table'
        self.expect("(")
        entries = []
        seen = set()
        while self.cur.kind != ")":
            key = self.expect("NAME", "имя ключа словаря")
            if key.value in seen:
                self.error(f"Повторяющийся ключ '{key.value}'", key)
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
        """|имя| - подстановка значения ранее объявленной константы.

        Константа видна только после своего объявления, поэтому
        циклические ссылки (a: |a|; или a: |b|; b: |a|;) невозможны
        и дают ошибку "не объявлена".
        """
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
    outputs = Parser(tokenize(text)).parse_program()
    root = ET.Element("config")
    for value in outputs:
        value_to_xml(value, root)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Учебный конфигурационный язык (stdin) -> XML (файл).")
    ap.add_argument("-o", "--output", required=True,
                    help="путь к выходному XML-файлу")
    args = ap.parse_args(argv)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    try:
        xml = translate(sys.stdin.read())
    except ConfigSyntaxError as e:
        print(f"Синтаксическая ошибка: {e}", file=sys.stderr)
        return 1
    header = '<?xml version="1.0" encoding="UTF-8"?>\n'
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(header + xml + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
