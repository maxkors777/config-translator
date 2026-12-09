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


def fails(testcase, text):
    with testcase.assertRaises(ConfigSyntaxError):
        translate(text)


class NumberTests(unittest.TestCase):
    def test_valid_numbers(self):
        for num in ["1e3", "+1.5E+2", "-2.e-3", "10.25e0", "0e0"]:
            root = parse(f"{num};")
            self.assertEqual(root.find("number").text, num)

    def test_number_without_exponent_is_error(self):
        fails(self, "42;")

    def test_bad_number(self):
        for bad in ["1e;", "+;", "1.5e+;"]:
            fails(self, bad)


class CommentTests(unittest.TestCase):
    def test_multiline_comment(self):
        root = parse("{ это\n многострочный\n комментарий }\n1e0;")
        self.assertEqual(len(root.findall("number")), 1)

    def test_comment_between_tokens(self):
        root = parse("x { c } : { c } 1e0 { c } ; |x| { c } ;")
        self.assertEqual(root.find("number").text, "1e0")

    def test_unclosed_comment(self):
        fails(self, "{ не закрыт\n1e0;")

    def test_stray_closing_brace(self):
        fails(self, "1e0; }")


class ArrayTests(unittest.TestCase):
    def test_array(self):
        root = parse("[ 1e0; 2e0; 3e0 ];")
        nums = [n.text for n in root.findall("array/number")]
        self.assertEqual(nums, ["1e0", "2e0", "3e0"])

    def test_empty_array(self):
        self.assertEqual(len(parse("[];").find("array")), 0)

    def test_trailing_semicolon(self):
        self.assertEqual(len(parse("[ 1e0; 2e0; ];").find("array")), 2)

    def test_nested_array(self):
        root = parse("[ [ 1e0; 2e0 ]; [ 3e0 ] ];")
        self.assertEqual(len(root.findall("array/array")), 2)

    def test_missing_separator(self):
        fails(self, "[ 1e0 2e0 ];")

    def test_unclosed_array(self):
        fails(self, "[ 1e0; 2e0;")


class TableTests(unittest.TestCase):
    def test_table(self):
        root = parse("table( a => 1e0, b => 2e0 );")
        names = [e.get("name") for e in root.findall("table/entry")]
        self.assertEqual(names, ["a", "b"])

    def test_empty_table(self):
        self.assertEqual(len(parse("table();").find("table")), 0)

    def test_trailing_comma(self):
        root = parse("table( a => 1e0, );")
        self.assertEqual(len(root.find("table")), 1)

    def test_nested_table_and_array(self):
        root = parse(
            "table( a => table( b => [ 1e0; table( c => 2e0 ) ] ) );")
        path = "table/entry/table/entry/array/table/entry/number"
        self.assertIsNotNone(root.find(path))

    def test_duplicate_key(self):
        fails(self, "table( a => 1e0, a => 2e0 );")

    def test_missing_arrow(self):
        fails(self, "table( a 1e0 );")

    def test_bad_key(self):
        fails(self, "table( 1a => 1e0 );")

    def test_unclosed_table(self):
        fails(self, "table( a => 1e0")

    def test_name_with_underscore_and_digits(self):
        root = parse("table( key_2 => 1e0 );")
        self.assertEqual(root.find("table/entry").get("name"), "key_2")


class ConstantTests(unittest.TestCase):
    def test_declaration_not_in_output(self):
        root = parse("a: 5e0; b: [ 1e0 ];")
        self.assertEqual(len(root), 0)

    def test_only_evaluated_in_output(self):
        root = parse("a: 5e0; b: 6e0; |b|;")
        self.assertEqual([n.text for n in root.findall("number")], ["6e0"])
        self.assertIsNone(root.find("constant"))

    def test_eval_number(self):
        root = parse("a: 5e0; |a|;")
        self.assertEqual(root.find("number").text, "5e0")

    def test_eval_in_array_and_table(self):
        root = parse("a: 5e0; b: [ |a|; |a| ]; c: table( k => |a| );"
                     " |b|; |c|;")
        self.assertEqual(len(root.findall("array/number")), 2)
        self.assertEqual(root.find("table/entry/number").text, "5e0")

    def test_eval_composite(self):
        root = parse("a: [ 1e0; 2e0 ]; t: table( x => |a| ); |t|;")
        self.assertEqual(len(root.findall("table/entry/array/number")), 2)

    def test_eval_nested_chain(self):
        root = parse("a: 1e0; b: [ |a| ]; c: table( k => |b| ); |c|;")
        self.assertEqual(root.find("table/entry/array/number").text, "1e0")

    def test_undefined_constant(self):
        fails(self, "|nope|;")

    def test_use_before_declaration(self):
        fails(self, "x: |b|; b: 1e0;")

    def test_self_reference_is_error(self):
        fails(self, "a: |a|;")

    def test_cyclic_reference_is_error(self):
        fails(self, "a: |b|; b: |a|;")

    def test_redeclaration(self):
        fails(self, "a: 1e0; a: 2e0;")

    def test_unclosed_eval(self):
        fails(self, "a: 1e0; |a;")

    def test_copy_is_independent(self):
        root = parse("a: [ 1e0 ]; b: [ |a|; |a| ]; |b|;")
        self.assertEqual(len(root.findall("array/array")), 2)


class GeneralSyntaxTests(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(len(parse("")), 0)

    def test_missing_semicolon(self):
        fails(self, "a: 1e0")

    def test_missing_semicolon_after_eval(self):
        fails(self, "a: 1e0; |a|")

    def test_missing_colon(self):
        fails(self, "a 1e0;")

    def test_invalid_character(self):
        fails(self, "1e0; @")

    def test_error_position(self):
        with self.assertRaises(ConfigSyntaxError) as ctx:
            translate("a: 1e0;\nb: 42;")
        self.assertEqual(ctx.exception.line, 2)


class CliTests(unittest.TestCase):
    def run_cli(self, text, out):
        script = os.path.join(ROOT, "config_lang.py")
        return subprocess.run(
            [sys.executable, script, "--output", out],
            input=text.encode("utf-8"), capture_output=True)

    def test_cli_success(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out.xml")
            r = self.run_cli("a: 1e0; |a|;", out)
            self.assertEqual(r.returncode, 0)
            root = ET.parse(out).getroot()
            self.assertEqual(root.tag, "config")
            self.assertEqual(root.find("number").text, "1e0")

    def test_cli_error(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out.xml")
            r = self.run_cli("a: 1;", out)
            self.assertEqual(r.returncode, 1)
            self.assertIn("Синтаксическая ошибка".encode("utf-8"),
                          r.stderr)
            self.assertFalse(os.path.exists(out))

    def test_examples(self):
        ex = os.path.join(ROOT, "examples")
        names = [n for n in os.listdir(ex) if n.endswith(".conf")]
        self.assertEqual(len(names), 3)
        for name in names:
            with open(os.path.join(ex, name), encoding="utf-8") as f:
                root = parse(f.read())
            self.assertIsNone(root.find("constant"))
            self.assertGreater(len(root), 0)


class StyleTests(unittest.TestCase):
    def test_line_length_not_over_79(self):
        files = [os.path.join(ROOT, "config_lang.py"), __file__]
        ex = os.path.join(ROOT, "examples")
        files += [os.path.join(ex, n) for n in os.listdir(ex)
                  if n.endswith(".conf")]
        for path in files:
            with open(path, encoding="utf-8") as f:
                for num, line in enumerate(f, 1):
                    self.assertLessEqual(
                        len(line.rstrip("\n")), 79,
                        f"{os.path.basename(path)}:{num}")


if __name__ == "__main__":
    unittest.main()
