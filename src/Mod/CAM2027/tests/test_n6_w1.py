# SPDX-License-Identifier: LGPL-2.1-or-later
"""Soir nuit 6, lot W1 (C138) : l'observateur ``rawpath.RawPathGuard.slotChangedObject`` ne doit jamais lever
(FreeCAD affichait « Unknown exception while reading attribute 'Object' » : fournisseur de vue d'un objet supprimé
ou document en fermeture, ``getattr(..., default)`` n'attrape que AttributeError)."""

import unittest

from cam2027.gui import rawpath


class _Boom(object):
    """Comme un fournisseur de vue dont l'objet est supprimé : lire l'attribut lève autre chose qu'AttributeError."""

    @property
    def Object(self):
        raise RuntimeError("Unknown exception while reading attribute 'Object'")

    @property
    def Visibility(self):
        raise RuntimeError("deleted")


class _DocBoom(object):
    @property
    def Document(self):
        raise ReferenceError("Cannot access attribute 'Document' of deleted object")


class _VoOfDead(object):
    Visibility = True
    Object = _DocBoom()


class TestObserverNeverRaises(unittest.TestCase):
    def setUp(self):
        self.guard = rawpath.RawPathGuard()
        rawpath._pending.clear()

    def test_deleted_view_provider(self):
        self.guard.slotChangedObject(_Boom(), "Visibility")

    def test_deleted_object(self):
        self.guard.slotChangedObject(_VoOfDead(), "Visibility")

    def test_object_without_attributes(self):
        self.guard.slotChangedObject(object(), "Visibility")
        self.guard.slotChangedObject(None, "Visibility")

    def test_other_property_ignored(self):
        self.guard.slotChangedObject(_Boom(), "ShapeColor")

    def test_pending_not_polluted(self):
        self.guard.slotChangedObject(_Boom(), "Visibility")
        self.assertFalse(rawpath._pending)


if __name__ == "__main__":
    unittest.main()
