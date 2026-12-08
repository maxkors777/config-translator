import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from config_lang import ConfigSyntaxError, translate  # noqa: E402


def parse(text):
    return ET.fromstring(translate(text))


class NumberTests(unittest.TestCase):
    def test_valid_numbers(self):
        for num in ["1e3", "+1.5E+2", "-2.e-3", "10.25e0", "0e0"]:
            root = parse(f"x: {num};")
            self.assertEqual(root.find("constant/number").text, num)

    def test_number_without_exponent_is_error(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("x: 42;")

    def test_bad_number(self):
        for bad in ["x: 1e;", "x: +;", "x: 1.5e+;"]:
            with self.assertRaises(ConfigSyntaxError):
                translate(bad)


class CommentTests(unittest.TestCase):
    def test_multiline_comment(self):
        root = parse("{ это\n многострочный\n комментарий }\nx: 1e0;")
        self.assertEqual(len(root.findall("constant")), 1)

    def test_comment_between_tokens(self):
        root = parse("x { c } : { c } 1e0 { c } ;")
        self.assertEqual(root.find("constant").get("name"), "x")

    def test_unclosed_comment(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("{ не закрыт\nx: 1e0;")

    def test_stray_closing_brace(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("x: 1e0; }")


class ArrayTests(unittest.TestCase):
    def test_array(self):
        root = parse("a: [ 1e0; 2e0; 3e0 ];")
        nums = [n.text for n in root.findall("constant/array/number")]
        self.assertEqual(nums, ["1e0", "2e0", "3e0"])

    def test_empty_array(self):
        self.assertEqual(len(parse("a: [];").find("constant/array")), 0)

    def test_trailing_semicolon(self):
        self.assertEqual(len(parse("a: [ 1e0; 2e0; ];").find("constant/array")), 2)

    def test_nested_array(self):
        root = parse("a: [ [ 1e0; 2e0 ]; [ 3e0 ] ];")
        inner = root.findall("constant/array/array")
        self.assertEqual(len(inner), 2)

    def test_missing_separator(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: [ 1e0 2e0 ];")

    def test_unclosed_array(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: [ 1e0; 2e0;")


class TableTests(unittest.TestCase):
    def test_table(self):
        root = parse("t: table( a => 1e0, b => 2e0 );")
        entries = root.findall("constant/table/entry")
        self.assertEqual([e.get("name") for e in entries], ["a", "b"])

    def test_empty_table(self):
        self.assertEqual(len(parse("t: table();").find("constant/table")), 0)

    def test_trailing_comma(self):
        self.assertEqual(len(parse("t: table( a => 1e0, );").find("constant/table")), 1)

    def test_nested_table_and_array(self):
        root = parse("t: table( a => table( b => [ 1e0; table( c => 2e0 ) ] ) );")
        self.assertIsNotNone(root.find("constant/table/entry/table/entry/array/table/entry/number"))

    def test_duplicate_key(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("t: table( a => 1e0, a => 2e0 );")

    def test_missing_arrow(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("t: table( a 1e0 );")

    def test_bad_key(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("t: table( 1a => 1e0 );")

    def test_unclosed_table(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("t: table( a => 1e0")

    def test_name_with_underscore_and_digits(self):
        root = parse("my_Const1: table( key_2 => 1e0 );")
        self.assertEqual(root.find("constant").get("name"), "my_Const1")


class ConstantTests(unittest.TestCase):
    def test_eval_number(self):
        root = parse("a: 5e0; b: |a|;")
        self.assertEqual(root.findall("constant")[1].find("number").text, "5e0")

    def test_eval_in_array_and_table(self):
        root = parse("a: 5e0; b: [ |a|; |a| ]; c: table( k => |a| );")
        self.assertEqual(len(root.findall("constant")[1].findall("array/number")), 2)
        self.assertEqual(root.findall("constant")[2].find("table/entry/number").text, "5e0")

    def test_eval_composite(self):
        root = parse("a: [ 1e0; 2e0 ]; t: table( x => |a| );")
        self.assertEqual(len(root.findall("constant")[1].findall("table/entry/array/number")), 2)

    def test_eval_nested_chain(self):
        root = parse("a: 1e0; b: [ |a| ]; c: table( k => |b| );")
        self.assertEqual(root.findall("constant")[2].find("table/entry/array/number").text, "1e0")

    def test_undefined_constant(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: |nope|;")

    def test_use_before_declaration(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: |b|; b: 1e0;")

    def test_redeclaration(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: 1e0; a: 2e0;")

    def test_unclosed_eval(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: 1e0; b: |a;")


class GeneralSyntaxTests(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(len(parse("")), 0)

    def test_missing_semicolon(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: 1e0")

    def test_missing_colon(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a 1e0;")

    def test_invalid_character(self):
        with self.assertRaises(ConfigSyntaxError):
            translate("a: 1e0; @")

    def test_error_position(self):
        with self.assertRaises(ConfigSyntaxError) as ctx:
            translate("a: 1e0;\nb: 42;")
        self.assertEqual(ctx.exception.line, 2)


class CliTests(unittest.TestCase):
    def run_cli(self, text, out):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "config_lang.py"), "--output", out],
            input=text, capture_output=True, text=True, encoding="utf-8")

    def test_cli_success(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out.xml")
            r = self.run_cli("a: 1e0;", out)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(ET.parse(out).getroot().tag, "config")

    def test_cli_error(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out.xml")
            r = self.run_cli("a: 1;", out)
            self.assertEqual(r.returncode, 1)
            self.assertIn("Синтаксическая ошибка", r.stderr)
            self.assertFalse(os.path.exists(out))

    def test_examples(self):
        ex = os.path.join(ROOT, "examples")
        for name in os.listdir(ex):
            if name.endswith(".conf"):
                with open(os.path.join(ex, name), encoding="utf-8") as f:
                    parse(f.read())


if __name__ == "__main__":
    unittest.main()
