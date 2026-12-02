import os
import unittest

from tests.test_n6_post4 import project


class TestMachinePageFieldWidth(unittest.TestCase):
    def test_tailstock_and_axis_fields_keep_a_readable_width(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from cam2027.gui.qt import QtWidgets
        from cam2027.gui.preparepages import MachinePage

        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        proj, _source = project("J3 machine page")
        self.addCleanup(proj.close)
        page = MachinePage(proj)
        self.addCleanup(page.deleteLater)
        for field in list(page.a_fields.values()) + list(page.chuck_fields.values()):
            self.assertGreaterEqual(field.minimumWidth(), 90)


if __name__ == "__main__":
    unittest.main()
