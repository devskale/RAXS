import unittest

from eu_cases import paragraphs

ROW = '<tr><td><p id="point{n}">{n}</p></td><td><p>{text}</p></td></tr>'


class EuCasesTest(unittest.TestCase):
    def test_numbered_paragraphs(self):
        rows = ROW.format(n=7, text="Urteil <a>C\u2011652/22</a>,\n Rn. 45") + "<tr><td>8</td><td>keine Randnummer</td></tr>"
        page = f'<html xmlns="http://www.w3.org/1999/xhtml"><body><table>{rows}</table></body></html>'
        self.assertEqual(paragraphs(page.encode()), {7: "Urteil C-652/22, Rn. 45"})


if __name__ == "__main__":
    unittest.main()
