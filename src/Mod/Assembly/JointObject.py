# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2023 Ondsel
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

import math

import FreeCAD as App
import Part

from PySide import QtCore
from PySide.QtCore import QT_TRANSLATE_NOOP
from collections.abc import Sequence

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtGui, QtWidgets

__title__ = "Assembly Joint object"
__author__ = "Ondsel"
__url__ = "https://www.freecad.org"

from pivy import coin
import UtilsAssembly
import Preferences

from SoSwitchMarker import SoSwitchMarker

translate = App.Qt.translate

TranslatedJointTypes = [
    translate("Assembly", "Fixed"),
    translate("Assembly", "Revolute"),
    translate("Assembly", "Cylindrical"),
    translate("Assembly", "Slider"),
    translate("Assembly", "Ball"),
    translate("Assembly", "Distance"),
    translate("Assembly", "Parallel"),
    translate("Assembly", "Perpendicular"),
    translate("Assembly", "Angle"),
    translate("Assembly", "RackPinion"),
    translate("Assembly", "Screw"),
    translate("Assembly", "Gears"),
    translate("Assembly", "Belt"),
    translate("Assembly", "Tangent"),
]

JointTypes = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Ball",
    "Distance",
    "Parallel",
    "Perpendicular",
    "Angle",
    "RackPinion",
    "Screw",
    "Gears",
    "Belt",
    # FCPROJECT-PATCH (2026-10-16, plans/2026-10-16-tangent-joint.md): am Ende angehaengt, damit
    # die Indizes bestehender Dateien gleich bleiben (muss zu JointType in AssemblyUtils.h passen).
    "Tangent",
]

# FCPROJECT-PATCH (2026-10-16/18): Tangent - Vertex oder Kante an einer Kante oder Flaeche, also
# nicht zwei Vertices und nicht zwei Flaechen.
JointTangentElementTypes = ["Vertex", "Edge", "Face"]


def tangentElementType(reference):
    """Elementtyp einer Tangent-Referenz: Vertex/Edge/Face; ein Bezugspunkt (App::Point) ohne
    Unterelement zaehlt als Vertex, sonst "" (2026-11-21)."""
    if not reference or len(reference) < 2 or not reference[1]:
        return ""
    elt_type, _ = UtilsAssembly.extract_type_and_number(
        UtilsAssembly.getElementName(reference[1][0])
    )
    if elt_type:
        return elt_type
    obj = UtilsAssembly.getObject(reference)
    if obj is not None and obj.isDerivedFrom("App::Point"):
        return "Vertex"
    return ""


# FCPROJECT-PATCH (2026-11-21, Nutzer): Anzeige im Gelenk-Dialog. Schluessel = sortiertes Paar.
TangentPairTexts = {
    ("Edge", "Vertex"): "Punkt gleitet auf der Kurve (am offenen Kurvenende Anschlag). Grenzen: "
    "Weg entlang der Kurve ab dem Kurvenanfang.",
    ("Face", "Vertex"): "Punkt gleitet auf der Fläche.",
    ("Edge", "Face"): "Kante berührt die Fläche von einer Seite und kann abrollen und gleiten.",
    ("Edge", "Edge"): "Kante berührt die andere Kante von einer Seite.",
}
# Einseitiger Kontakt: hier waehlt "Umkehren" die andere Seite.
TangentOneSidedPairs = (("Edge", "Face"), ("Edge", "Edge"))


def tangentPairKey(refs):
    types = [tangentElementType(r) for r in refs]
    return tuple(sorted(types)) if len(types) == 2 and all(types) else None


def tangentGlobalShape(ref):
    """Unterelement einer Tangent-Referenz in Weltkoordinaten (ueber die Baugruppe)."""
    import Part

    root, sub = ref[0], ref[1][0]
    parents = root.Parents
    if parents is not None and len(parents) == 1 and len(parents[0]) == 2:
        root, sub = parents[0][0], parents[0][1] + sub
    return Part.getShape(root, sub, needSubElement=True)


def tangentArcPosition(refs):
    """FCPROJECT-PATCH (2026-11-22): Punkt auf Kurve - Weg des Punkts entlang der Kurve als
    Bogenlaenge ab dem Kurvenanfang (wie die Grenzen LengthMin/LengthMax im Solver,
    ASMTNurbsPointOnCurveJoint). None, wenn die Auswahl nicht Punkt + Kante ist."""
    if tangentPairKey(refs) != ("Edge", "Vertex"):
        return None
    try:
        edge_ref = next(r for r in refs if tangentElementType(r) == "Edge")
        point_ref = next(r for r in refs if r is not edge_ref)
        edge = tangentGlobalShape(edge_ref).Edges[0]
        point = tangentGlobalShape(point_ref)
        point = point.Vertexes[0].Point if point.Vertexes else point.BoundBox.Center
        u0, u1 = edge.FirstParameter, edge.LastParameter
        u = min(max(edge.Curve.parameter(point), u0), u1)
        return edge.Curve.length(u0, u) if u > u0 else 0.0
    except Exception:  # noqa: BLE001
        return None

JointUsingAngle = [
    "Angle",
]

JointUsingDistance = [
    "Distance",
    "RackPinion",
    "Screw",
    "Gears",
    "Belt",
    # FCPROJECT-PATCH (2026-11-22): Abstand der Beruehrung beim Tangent-Gelenk.
    "Tangent",
]

JointUsingDistance2 = [
    "Gears",
    "Belt",
]

JointNoNegativeDistance = [
    "Gears",
    "Belt",
]

JointUsingOffset = [
    "Fixed",
    "Revolute",
]

JointUsingRotation = [
    "Fixed",
    "Slider",
]

JointUsingReverse = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Distance",
    "Parallel",
]

JointUsingLimitLength = [
    "Cylindrical",
    "Slider",
]

JointUsingLimitAngle = [
    "Revolute",
    "Cylindrical",
]

JointUsingPreSolve = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Ball",
]

JointParallelForbidden = [
    "Angle",
    "Perpendicular",
]


def _isPlanarFaceRef(ref):
    """True, wenn die Referenz eine ebene Flaeche ist (Abstand Ebene-Ebene = Planar-Gelenk)."""
    try:
        obj, subs = ref[0], ref[1]
        shape = obj.getSubObject(subs[0] if subs else "")
        return isinstance(shape, Part.Face) and isinstance(shape.Surface, Part.Plane)
    except Exception:
        return False


def solveIfAllowed(assembly, storePrev=False):
    # FCPROJECT-PATCH (2026-09-13, "geerdetes Teil springt beim Joint-Anlegen" - siehe
    # docs/ARCHITECTURE.md §2.4): "assembly.Type == 'Assembly'" ersetzt durch
    # "assembly is not None" - assembly kommt hier IMMER aus getAssembly(joint), das laut
    # eigener Definition (isDerivedFrom("Assembly::AssemblyObject")-Pruefung) nur None oder ein
    # echtes AssemblyObject zurueckliefert. Die Type-Property wird aber nur EINMALIG, hartkodiert
    # in CommandCreateAssembly.py beim "Neue Baugruppe"-Befehl gesetzt - bei jeder Baugruppe, die
    # nicht ueber GENAU diesen Befehl entstanden ist (z.B. aeltere Dateien), bleibt sie leer, was
    # diese Pruefung fuer ein voellig normales, echtes AssemblyObject faelschlich False werden
    # liess. Live reproduziert: fuehrte in matchJCS()/ensureUnconnectedIsSecondRef() dazu, dass
    # ein bereits geerdetes Teil faelschlich als "beweglich" behandelt und sein Placement direkt
    # ueberschrieben wurde.
    if assembly is not None and Preferences.preferences().GetBool(
        "SolveInJointCreation", True
    ):
        assembly.solve(storePrev)


def getContext(obj):
    """Fetch the context of an object.

    FCPROJECT-PATCH (8): benutzt den internen, eindeutigen Object.Name statt
    des Labels. Labels sind in vielen realen Baugruppen alles andere als
    eindeutig (z.B. hat FreeCAD's eigener "Distance"-Joint-Standardtext das
    Label "Abstand" fuer JEDEN so erzeugten Joint), wodurch Diagnose-Meldungen
    wie "Assembly joint 'Baugruppe.Abstand' has an invalid Reference1..." den
    betroffenen Joint unter mehreren gleich benannten nicht identifizieren
    liessen - der eindeutige Name (z.B. "Joint013") laesst sich dagegen direkt
    per getObject() im Python-Konsolen/Report-View wiederfinden.
    """
    context = []
    current = obj

    while current:
        context.insert(0, current.Name)
        # Get the immediate parent object
        parents = getattr(current, "InList", [])
        current = parents[0] if parents else None
    return ".".join(context)


# The joint object consists of 2 JCS (joint coordinate systems) and a Joint Type.
# A JCS is a placement that is computed (unless it is detached) from references (PropertyXLinkSubHidden) that links to :
# - An object: this can be any Part::Feature solid. Or a PartDesign Body. Or a App::Link to those.
# - An element name: This can be either a face, an edge, a vertex or empty. Empty means that the Object placement will be used
# - A vertex name: For faces and edges, we need to specify which vertex of said face/edge to use
# Both element names hold the full path to the object.
# From these a placement is computed. It is relative to the Object.
class Joint:
    def __init__(self, joint, type_index):
        joint.Proxy = self

        joint.addExtension("App::SuppressibleExtensionPython")

        joint.addProperty(
            "App::PropertyEnumeration",
            "JointType",
            "Joint",
            QT_TRANSLATE_NOOP("App::Property", "The type of the joint"),
            locked=True,
        )
        joint.JointType = JointTypes  # sets the list
        joint.JointType = JointTypes[type_index]  # set the initial value

        self.createProperties(joint)

        self.setJointConnectors(joint, [])

    def onDocumentRestored(self, joint):
        self.createProperties(joint)

    def createProperties(self, joint):
        self.migrationScript(joint)
        self.migrationScript2(joint)
        self.migrationScript3(joint)
        self.migrationScript4(joint)
        self.migrationScript5(joint)
        self.migrationScript6(joint)
        self.migrationScript7(joint)

        # First Joint Connector
        if not hasattr(joint, "Reference1"):
            self.addReference1Property(joint)

        if not hasattr(joint, "Placement1"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Placement1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the local coordinate system within Reference1's object that will be used for the joint",
                ),
                locked=True,
            )

        if not hasattr(joint, "Detach1"):
            joint.addProperty(
                "App::PropertyBool",
                "Detach1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This prevents Placement1 from recomputing, enabling custom positioning of the placement",
                ),
                locked=True,
            )

        if not hasattr(joint, "Offset1"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Offset1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the first connector of the joint",
                ),
                locked=True,
            )

        # Second Joint Connector
        if not hasattr(joint, "Reference2"):
            self.addReference2Property(joint)

        if not hasattr(joint, "Placement2"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Placement2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the local coordinate system within Reference2's object that will be used for the joint",
                ),
                locked=True,
            )

        if not hasattr(joint, "Detach2"):
            joint.addProperty(
                "App::PropertyBool",
                "Detach2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This prevents Placement2 from recomputing, enabling custom positioning of the placement",
                ),
                locked=True,
            )

        if not hasattr(joint, "Offset2"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Offset2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the second connector of the joint",
                ),
                locked=True,
            )

        # Other properties
        if not hasattr(joint, "Angle"):
            self.addAngleProperty(joint)

        if not hasattr(joint, "Distance"):
            self.addDistanceProperty(joint)

        if not hasattr(joint, "Distance2"):
            self.addDistance2Property(joint)

        if not hasattr(joint, "EnableLengthMin"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableLengthMin",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the minimum length limit of the joint",
                ),
                locked=True,
            )
            joint.EnableLengthMin = False

        if not hasattr(joint, "EnableLengthMax"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableLengthMax",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the maximum length limit of the joint",
                ),
                locked=True,
            )
            joint.EnableLengthMax = False

        if not hasattr(joint, "EnableAngleMin"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableAngleMin",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the minimum angle limit of the joint",
                ),
                locked=True,
            )
            joint.EnableAngleMin = False

        if not hasattr(joint, "EnableAngleMax"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableAngleMax",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the maximum angle limit of the joint",
                ),
                locked=True,
            )
            joint.EnableAngleMax = False

        if not hasattr(joint, "LengthMin"):
            self.addLengthMinProperty(joint)

        if not hasattr(joint, "LengthMax"):
            self.addLengthMaxProperty(joint)

        if not hasattr(joint, "AngleMin"):
            self.addAngleMinProperty(joint)

        if not hasattr(joint, "AngleMax"):
            self.addAngleMaxProperty(joint)

        joint.setPropertyStatus("Distance", "AllowNegativeValues")
        joint.setPropertyStatus("Distance2", "AllowNegativeValues")
        joint.setPropertyStatus("LengthMin", "AllowNegativeValues")
        joint.setPropertyStatus("LengthMax", "AllowNegativeValues")

    def addReference1Property(self, joint):
        joint.addProperty(
            "App::PropertyXLinkSub",
            "Reference1",
            "Joint Connector 1",
            QT_TRANSLATE_NOOP("App::Property", "The first reference of the joint"),
            locked=True,
        )

    def addReference2Property(self, joint):
        joint.addProperty(
            "App::PropertyXLinkSub",
            "Reference2",
            "Joint Connector 2",
            QT_TRANSLATE_NOOP("App::Property", "The second reference of the joint"),
            locked=True,
        )

    def addAngleProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "Angle",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the angle of the joint. It is used only by the Angle joint.",
            ),
            locked=True,
        )

    def addDistanceProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "Distance",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the distance of the joint. It is used only by the Distance joint and Rack and Pinion (pitch radius), Screw and Gears and Belt (radius1)",
            ),
            locked=True,
        )

    def addDistance2Property(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "Distance2",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the second distance of the joint. It is used only by the gear joint to store the second radius.",
            ),
            locked=True,
        )

    def addLengthMinProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "LengthMin",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the minimum limit for the length between both coordinate systems (along their z-axis)",
            ),
            locked=True,
        )

    def addLengthMaxProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "LengthMax",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the maximum limit for the length between both coordinate systems (along their z-axis)",
            ),
            locked=True,
        )

    def addAngleMinProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "AngleMin",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the minimum limit for the angle between both coordinate systems (between their x-axis)",
            ),
            locked=True,
        )

    def addAngleMaxProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "AngleMax",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the maximum limit for the angle between both coordinate systems (between their x-axis)",
            ),
            locked=True,
        )

    def migrationScript(self, joint):
        if hasattr(joint, "Object1") and isinstance(joint.Object1, str):
            objName = joint.Object1
            obj1 = UtilsAssembly.getObjectInPart(objName, joint.Part1)
            el1 = joint.Element1
            vtx1 = joint.Vertex1

            joint.removeProperty("Object1")
            joint.removeProperty("Element1")
            joint.removeProperty("Vertex1")

            joint.addProperty(
                "App::PropertyXLinkSub",
                "Object1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP("App::Property", "The first object of the joint"),
                locked=True,
            )

            joint.Object1 = [obj1, [el1, vtx1]]

        if hasattr(joint, "Object2") and isinstance(joint.Object2, str):
            objName = joint.Object2
            obj2 = UtilsAssembly.getObjectInPart(objName, joint.Part2)
            el2 = joint.Element2
            vtx2 = joint.Vertex2

            joint.removeProperty("Object2")
            joint.removeProperty("Element2")
            joint.removeProperty("Vertex2")

            joint.addProperty(
                "App::PropertyXLinkSub",
                "Object2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP("App::Property", "The second object of the joint"),
                locked=True,
            )

            joint.Object2 = [obj2, [el2, vtx2]]

    def migrationScript2(self, joint):
        def processObject(object_attr, reference_attr, part_attr, connector_label, order):
            try:
                if hasattr(joint, object_attr):
                    joint.addProperty(
                        "App::PropertyXLinkSubHidden",
                        reference_attr,
                        connector_label,
                        (
                            QT_TRANSLATE_NOOP("App::Property", "The first reference of the joint")
                            if order == "first"
                            else QT_TRANSLATE_NOOP(
                                "App::Property", "The second reference of the joint"
                            )
                        ),
                        locked=True,
                    )

                    obj = getattr(joint, object_attr)

                    base_obj = obj[0]
                    part = getattr(joint, part_attr)
                    elt = obj[1][0]
                    vtx = obj[1][1]

                    # Get the 'selection-root-obj' and the global path
                    root_obj, path = UtilsAssembly.getRootPath(base_obj, part)
                    base_obj = root_obj
                    elt = path + elt
                    vtx = path + vtx

                    setattr(joint, reference_attr, [base_obj, [elt, vtx]])

                    joint.removeProperty(object_attr)
                    joint.removeProperty(part_attr)

            except (AttributeError, IndexError, TypeError) as e:
                App.Console.PrintWarning(
                    f"{translate('Assembly', 'Assembly joint')} '{getContext(joint)}' "
                    f"{translate('Assembly', 'has an invalid')} '{object_attr}' "
                    f"{translate('Assembly', 'or related attributes')}. {str(e)}\n"
                )

        processObject("Object1", "Reference1", "Part1", "Joint Connector 1", "first")
        processObject("Object2", "Reference2", "Part2", "Joint Connector 2", "second")

    def migrationScript3(self, joint):
        if hasattr(joint, "Offset"):
            current_offset = joint.Offset  # App.Vector
            current_rotation = joint.Rotation  # float

            joint.removeProperty("Offset")
            joint.removeProperty("Rotation")

            joint.addProperty(
                "App::PropertyPlacement",
                "Offset1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the first connector of the joint",
                ),
                locked=True,
            )

            joint.addProperty(
                "App::PropertyPlacement",
                "Offset2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the second connector of the joint",
                ),
                locked=True,
            )

            joint.Offset2 = App.Placement(current_offset, App.Rotation(current_rotation, 0, 0))

    def migrationScript4(self, joint):
        def processReference(reference_attr):
            try:
                if hasattr(joint, reference_attr):
                    ref = getattr(joint, reference_attr)

                    refObj = ref[0]
                    if refObj is None:
                        return

                    refObj = refObj.getLinkedObject(False)

                    doc_name = refObj.Document.Name
                    sub1 = UtilsAssembly.fixBodyExtraFeatureInSub(doc_name, ref[1][0])
                    sub2 = UtilsAssembly.fixBodyExtraFeatureInSub(doc_name, ref[1][1])

                    if sub1 != ref[1][0] or sub2 != ref[1][1]:
                        setattr(joint, reference_attr, (ref[0], [sub1, sub2]))

            except (AttributeError, IndexError, TypeError) as e:
                App.Console.PrintWarning(
                    f"{translate('Assembly', 'Assembly joint')} '{getContext(joint)}' "
                    f"{translate('Assembly', 'has an invalid')} '{reference_attr}' "
                    f"{translate('Assembly', 'or related attributes')}. {str(e)}\n"
                )

        processReference("Reference1")
        processReference("Reference2")

    def migrationScript5(self, joint):
        if not joint.hasExtension("App::SuppressibleExtensionPython"):
            joint.addExtension("App::SuppressibleExtensionPython")

        if App.GuiUp:
            if not joint.ViewObject.hasExtension("Gui::ViewProviderSuppressibleExtensionPython"):
                joint.ViewObject.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

        if hasattr(joint, "Activated"):
            activated = joint.Activated
            if not activated:
                print(
                    "The 'Activated' property has been replaced by the 'Suppressed' property. The file has a deactivated joint that is being migrated. If you open this file in an older version, it will not be deactivated anymore."
                )
            joint.removeProperty("Activated")
            joint.Suppressed = not activated

    def migrationScript6(self, joint):
        """
        This script migrates properties with fixed types from PropertyFloat to the
        correct PropertyLength or PropertyAngle type.
        """
        if (
            hasattr(joint, "Distance")
            and joint.getTypeIdOfProperty("Distance") == "App::PropertyFloat"
        ):
            old_value = joint.Distance
            joint.setPropertyStatus("Distance", "-LockDynamic")
            joint.removeProperty("Distance")
            self.addDistanceProperty(joint)

            # Additionally "Angle" joint is now using Angle property instead of Distance as it did
            if joint.JointType == "Angle":
                self.addAngleProperty(joint)
                joint.Angle = old_value
            else:
                joint.Distance = old_value

        if (
            hasattr(joint, "Distance2")
            and joint.getTypeIdOfProperty("Distance2") == "App::PropertyFloat"
        ):
            old_value = joint.Distance2
            joint.setPropertyStatus("Distance2", "-LockDynamic")
            joint.removeProperty("Distance2")
            self.addDistance2Property(joint)
            joint.Distance2 = old_value

        if (
            hasattr(joint, "LengthMin")
            and joint.getTypeIdOfProperty("LengthMin") == "App::PropertyFloat"
        ):
            old_value = joint.LengthMin
            joint.setPropertyStatus("LengthMin", "-LockDynamic")
            joint.removeProperty("LengthMin")
            self.addLengthMinProperty(joint)
            joint.LengthMin = old_value

        if (
            hasattr(joint, "LengthMax")
            and joint.getTypeIdOfProperty("LengthMax") == "App::PropertyFloat"
        ):
            old_value = joint.LengthMax
            joint.setPropertyStatus("LengthMax", "-LockDynamic")
            joint.removeProperty("LengthMax")
            self.addLengthMaxProperty(joint)
            joint.LengthMax = old_value

        if (
            hasattr(joint, "AngleMin")
            and joint.getTypeIdOfProperty("AngleMin") == "App::PropertyFloat"
        ):
            old_value = joint.AngleMin
            joint.setPropertyStatus("AngleMin", "-LockDynamic")
            joint.removeProperty("AngleMin")
            self.addAngleMinProperty(joint)
            joint.AngleMin = old_value

        if (
            hasattr(joint, "AngleMax")
            and joint.getTypeIdOfProperty("AngleMax") == "App::PropertyFloat"
        ):
            old_value = joint.AngleMax
            joint.setPropertyStatus("AngleMax", "-LockDynamic")
            joint.removeProperty("AngleMax")
            self.addAngleMaxProperty(joint)
            joint.AngleMax = old_value

    def migrationScript7(self, joint):
        """
        Migrates PropertyXLinkSubHidden (Assembly-rooted) to PropertyXLinkSub (Component-rooted).
        """

        def migrate_prop(prop_name, add_method, assembly):
            if not hasattr(joint, prop_name):
                return

            # Only migrate if it's the old type
            if joint.getTypeIdOfProperty(prop_name) != "App::PropertyXLinkSubHidden":
                return

            old_ref = getattr(joint, prop_name)

            joint.setPropertyStatus(prop_name, "-LockDynamic")
            joint.removeProperty(prop_name)

            add_method(joint)

            if old_ref:
                root = old_ref[0]
                old_subs = old_ref[1]
                if old_subs:
                    comp, first_new_sub = UtilsAssembly.getComponentReference(
                        assembly, root, old_subs[0]
                    )

                    if comp:
                        new_subs = [first_new_sub]

                        # We can deduce the prefix length from the difference
                        # between old and new of the first item.
                        prefix_len = len(old_subs[0]) - len(first_new_sub)

                        for i in range(1, len(old_subs)):
                            sub = old_subs[i]
                            if len(sub) >= prefix_len:
                                new_subs.append(sub[prefix_len:])
                            else:
                                new_subs.append(sub)

                        setattr(joint, prop_name, [comp, new_subs])

        assembly = self.getAssembly(joint)
        migrate_prop("Reference1", self.addReference1Property, assembly)
        migrate_prop("Reference2", self.addReference2Property, assembly)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def getAssembly(self, joint):
        for obj in joint.InList:
            if obj.isDerivedFrom("Assembly::AssemblyObject"):
                return obj
            elif obj.isDerivedFrom("Assembly::AssemblyLink"):
                return self.getAssembly(obj)

        return None

    def setJointType(self, joint, newType):
        oldType = joint.JointType
        if newType != oldType:
            # FCPROJECT-PATCH (2026-10-16, Tangent-Gelenk): Joints aus aelteren Dateien tragen die
            # Typliste ihres Erstellungsstands, ohne die spaeter angehaengten Typen. Liste erst
            # erneuern, die bestehenden Indizes bleiben dabei gleich.
            if newType not in joint.getEnumerationsOfProperty("JointType"):
                joint.JointType = JointTypes
                joint.JointType = oldType
            joint.JointType = newType

    def onChanged(self, joint, prop):
        """Do something when a property has changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")

        # during loading the onchanged may be triggered before full init.
        if App.isRestoring():
            return

        if prop == "JointType":
            newType = joint.JointType
            tr_new_type = TranslatedJointTypes[JointTypes.index(newType)]

            # Find the old joint type in the label and replace it
            for i, old_type_name in enumerate(JointTypes):
                if old_type_name == newType:
                    continue
                tr_old_type = TranslatedJointTypes[i]
                if tr_old_type in joint.Label:
                    joint.Label = joint.Label.replace(tr_old_type, tr_new_type)
                    break

        if prop == "Reference1" or prop == "Reference2":
            joint.recompute()

        if (
            not hasattr(joint, "Reference1")
            or not hasattr(joint, "Reference2")
            or joint.Reference1 is None
            or joint.Reference2 is None
        ):
            return

        if prop == "Offset1" or prop == "Offset2":
            self.updateJCSPlacements(joint)

            presolved = joint.JointType in JointUsingPreSolve and self.preSolve(joint, False)

            assembly = self.getAssembly(joint)
            # FCPROJECT-PATCH (2026-09-13, siehe solveIfAllowed() oben fuer Begruendung):
            isAssembly = assembly is not None
            if isAssembly and not presolved:
                solveIfAllowed(assembly)
            else:
                self.updateJCSPlacements(joint)

        if prop == "Distance" and joint.JointType == "Distance":
            solveIfAllowed(self.getAssembly(joint))

        if prop == "Angle" and joint.JointType == "Angle":
            if joint.Angle != 0.0:
                self.preventParallel(joint)
            solveIfAllowed(self.getAssembly(joint))

    def execute(self, joint):
        errStr = joint.Label + ": " + QT_TRANSLATE_NOOP("Assembly", "Broken link in: ")
        if (
            hasattr(joint, "Reference1")
            and joint.Reference1 is not None
            and len(joint.Reference1) == 2
            and len(joint.Reference1[1]) != 0
            and (joint.Reference1[1][0].find("?") != -1)
        ):
            raise Exception(errStr + "Reference1")

        if (
            hasattr(joint, "Reference2")
            and joint.Reference2 is not None
            and len(joint.Reference2) == 2
            and len(joint.Reference2[1]) != 0
            and (joint.Reference2[1][0].find("?") != -1)
        ):
            raise Exception(errStr + "Reference2")

        self.updateJCSPlacements(joint)

    def setJointConnectors(self, joint, refs):
        # current selection is a vector of strings like "Assembly.Assembly1.Assembly2.Body.Pad.Edge16" including both what selection return as obj_name and obj_sub
        assembly = self.getAssembly(joint)
        # FCPROJECT-PATCH (2026-09-13, siehe solveIfAllowed() oben fuer Begruendung):
        isAssembly = assembly is not None

        if len(refs) >= 1:
            joint.Reference1 = refs[0]
        else:
            joint.Reference1 = None
            joint.Placement1 = App.Placement()
            self.partMovedByPresolved = None

        if len(refs) >= 2:
            joint.Reference2 = refs[1]

            self.ensureUnconnectedIsSecondRef(joint)

            if joint.JointType in JointUsingPreSolve:
                self.preSolve(joint)
            elif joint.JointType in JointParallelForbidden:
                self.preventParallel(joint)
            elif joint.JointType in ("Distance", "Parallel"):
                self.preSolveFlush(joint)

            if isAssembly:
                solveIfAllowed(assembly, True)
            else:
                self.updateJCSPlacements(joint)

        else:
            joint.Reference2 = None
            joint.Placement2 = App.Placement()
            if isAssembly:
                assembly.undoSolve()
            self.undoPreSolve(joint)

    def updateJCSPlacements(self, joint):
        if not joint.Detach1:
            joint.Placement1 = self.findPlacement(joint, joint.Reference1, 0)

        if not joint.Detach2:
            joint.Placement2 = self.findPlacement(joint, joint.Reference2, 1)

        self.redrawJointPlacements(joint)

    def redrawJointPlacements(self, joint):
        if joint.ViewObject:
            proxy = joint.ViewObject.Proxy
            # FCPROJECT-PATCH (2026-09-22, live gefunden ueber einen gespeicherten Bugreport-
            # Repro nach dem Neuladen): execute() (unten) ruft ueber updateJCSPlacements()
            # unbedingt hierher - anders als onChanged() (das oben bereits per App.isRestoring()
            # abbricht) hat execute() keinen solchen Schutz, wird aber wie jede andere
            # DocumentObject-execute()-Methode auch WAEHREND des Dokument-Neuladens vom
            # Abhaengigkeitsgraphen aufgerufen. Zu diesem Zeitpunkt kann
            # joint.ViewObject.Proxy noch ein FreeCAD-interner Platzhalterwert (ein int) sein -
            # die eigentliche ViewProviderJoint-Instanz wird erst spaeter (attach()/
            # onDocumentRestored() der Gui-Seite) eingesetzt. Reines Wahrheitswert-Pruefen
            # (`if proxy:`) reicht nicht, ein solcher Platzhalter kann selbst truthy sein (z.B.
            # 1) - Absturz "AttributeError: 'int' object has no attribute
            # 'redrawJointPlacements'" live reproduziert, auch in Vanilla-FreeCAD bestaetigt
            # (kein Sandbox-Regressionsfall). Fix: statt Wahrheitswert das tatsaechlich benoetigte
            # Attribut pruefen.
            if proxy and hasattr(proxy, "redrawJointPlacements"):
                proxy.redrawJointPlacements(joint)

    """
    So here we want to find a placement that corresponds to a local coordinate system that would be placed at the selected vertex.
    - obj is usually a App::Link to a PartDesign::Body, or primitive, fasteners. But can also be directly the object.1
    - elt can be a face, an edge or a vertex.
    - If elt is a vertex, then vtx = elt And placement is vtx coordinates without rotation.
    - if elt is an edge, then vtx = edge start/end vertex depending on which is closer. If elt is an arc or circle, vtx can also be the center. The rotation is the plane normal to the line positioned at vtx. Or for arcs/circle, the plane of the arc.
    - if elt is a plane face, vtx is the face vertex (to the list of vertex we need to add arc/circle centers) the closer to the mouse. The placement is the plane rotation positioned at vtx
    - if elt is a cylindrical face, vtx can also be the center of the arcs of the cylindrical face.
    """

    def findPlacement(self, joint, ref, index=0):
        ignoreVertex = joint.JointType == "Distance"
        plc = UtilsAssembly.findPlacement(ref, ignoreVertex)

        # We apply the attachment offsets.
        if index == 0:
            plc = plc * joint.Offset1
        else:
            plc = plc * joint.Offset2

        return plc

    def flipOnePart(self, joint):
        self.matchJCS(joint, False, True)

    def flipTangentSide(self, joint):
        """FCPROJECT-PATCH (2026-11-21): Tangent mit einseitigem Kontakt (Kante an Flaeche, Kante
        an Kante) auf die andere Seite legen. Der Solver nimmt die Seite, auf der das Teil beim
        Loesen liegt - deshalb das bewegliche Teil um 180 Grad um die Tangente der Kante am
        Beruehrpunkt drehen: der Beruehrpunkt bleibt, die Kante liegt danach gespiegelt auf der
        anderen Seite. Keine neue Eigenschaft, die Datei bleibt kompatibel."""
        import Part

        refs = [joint.Reference1, joint.Reference2]
        if tangentPairKey(refs) not in TangentOneSidedPairs:
            return False
        types = [tangentElementType(r) for r in refs]
        rank = {"Vertex": 1, "Edge": 2, "Face": 3}
        # Seite J (wie makeMbdJointTangent): die niedrigere Geometrie, bei Gleichstand Referenz 2.
        j_index = 0 if rank[types[0]] < rank[types[1]] else 1
        i_index = 1 - j_index

        try:
            shape_j = tangentGlobalShape(refs[j_index])
            shape_i = tangentGlobalShape(refs[i_index])
            _d, pairs, _info = shape_j.distToShape(shape_i)
            contact = pairs[0][0]
            edge = shape_j.Edges[0]
            tangent = edge.tangentAt(edge.Curve.parameter(contact))
        except Exception as e:  # noqa: BLE001
            App.Console.PrintWarning(f"Tangent-Gelenk: Seite nicht umkehrbar ({e}).\n")
            return False

        assembly = self.getAssembly(joint)
        parts = [UtilsAssembly.getMovingPart(refs[j_index]), UtilsAssembly.getMovingPart(refs[i_index])]
        moving = next(
            (p for p in parts if p is not None and not (assembly and assembly.isPartGrounded(p))),
            None,
        )
        if moving is None:
            return False
        to_move = [moving]
        if assembly is not None:
            to_move += assembly.getDownstreamParts(moving, joint)
        turn = App.Placement(App.Vector(), App.Rotation(tangent, 180), contact)
        for part in to_move:
            part.Placement = turn * part.Placement
        # Ausdruecklicher Klick: immer loesen (nicht von "SolveInJointCreation" abhaengig), die
        # Kurve liegt nach der Drehung nur tangential an, die Kruemmung passt noch nicht.
        if assembly is not None:
            assembly.solve()
        return True

    def preSolve(self, joint, savePlc=True):
        # The goal of this is to put the part in the correct position to avoid wrong placement by the solve.

        # we actually don't want to match perfectly the JCS, it is best to match them
        # in the current closest direction, ie either matched or flipped.
        self.matchJCS(joint, savePlc)

    def matchJCS(self, joint, savePlc=True, reverse=False):
        assembly = self.getAssembly(joint)
        sameDir = self.areJcsSameDir(joint)
        if reverse:
            sameDir = not sameDir

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        if not part1 or not part2:
            return False

        # FCPROJECT-PATCH (2026-09-13, siehe solveIfAllowed() oben fuer Begruendung):
        isAssembly = assembly is not None
        if isAssembly:
            joint.Suppressed = True
            part1Connected = assembly.isPartConnected(part1)
            part2Connected = assembly.isPartConnected(part2)
            joint.Suppressed = False
        else:
            part1Connected = True
            part2Connected = False

        moving_part = None
        moving_part_ref = None
        fixed_part_ref = None
        moving_placement = None
        fixed_placement = None

        if not part1Connected and part1:
            moving_part = part1
            moving_part_ref = joint.Reference1
            fixed_part_ref = joint.Reference2
            moving_placement = joint.Placement1
            fixed_placement = joint.Placement2
        elif not part2Connected and part2:
            moving_part = part2
            moving_part_ref = joint.Reference2
            fixed_part_ref = joint.Reference1
            moving_placement = joint.Placement2
            fixed_placement = joint.Placement1
        else:
            # Both parts are constrained, or something is invalid. Nothing to pre-solve.
            return False

        parts_to_move = [moving_part]
        if isAssembly:
            parts_to_move = parts_to_move + assembly.getDownstreamParts(moving_part, joint)

        if savePlc:
            self.partsMovedByPresolved = {p: p.Placement for p in parts_to_move}

        moving_part_global_jcs = UtilsAssembly.getJcsGlobalPlc(moving_placement, moving_part_ref)
        fixed_part_global_jcs = UtilsAssembly.getJcsGlobalPlc(fixed_placement, fixed_part_ref)

        if not sameDir:
            moving_part_global_jcs = UtilsAssembly.flipPlacement(moving_part_global_jcs)

        if joint.JointType == "Slider":
            # A Slider joint has one free translational DOF along the JCS's local Z axis
            # (see e.g. offsetSpinbox binding to Offset2.Base.z). Fully matching the JCS
            # here - as done below for other joint types - would collapse that free DOF
            # onto the fixed part's position instead of preserving the part's own position
            # along the slide axis. This matters specifically because preSolve()/matchJCS()
            # can run before the mbD solver considers this joint "connected" - e.g. on the
            # very first recompute after loading a file, triggered indirectly by an
            # ExpressionEngine-bound Offset property re-evaluating - in which case this used
            # to snap the whole downstream chain onto the fixed part's slide position
            # (issue: chained Slider joints collapse to the grounded part's position on a
            # cold recompute).
            local = fixed_part_global_jcs.inverse() * moving_part_global_jcs
            correctedLocal = App.Placement(App.Vector(0, 0, local.Base.z), App.Rotation())
            correctedMovingGlobalJcs = fixed_part_global_jcs * correctedLocal
            transform_plc = correctedMovingGlobalJcs * moving_part_global_jcs.inverse()
        else:
            transform_plc = fixed_part_global_jcs * moving_part_global_jcs.inverse()

        for part in parts_to_move:
            part.Placement = transform_plc * part.Placement

        return True

    def preSolveFlush(self, joint, savePlc=True):
        """FCPROJECT-PATCH (2026-10-31, Regel C8 in docs/CONSTRAINTS.md): Planar-Gelenk (Abstand
        Ebene-Ebene) und Parallel-Gelenk stehen standardmaessig buendig, mit gleichsinnigen
        JCS-z-Achsen. Steht das bewegliche Teil beim Anlegen auf der entgegengesetzten Seite, aber
        nicht sauber gegeneinander (mehr als 10 Grad), wird es um 180 Grad um die x-Achse seiner
        JCS geklappt - ohne Verschieben. Der Solver haelt danach die naehere Seite fest
        (AssemblyObject::jointVariant()); sauber gegeneinander gesetzte Gelenke und "Ausrichtung
        wechseln" bleiben so, wie sie sind."""
        if joint.JointType == "Distance" and not (
            _isPlanarFaceRef(joint.Reference1) and _isPlanarFaceRef(joint.Reference2)
        ):
            return False
        jcs1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        jcs2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
        zAxis = App.Vector(0, 0, 1)
        dot = jcs1.Rotation.multVec(zAxis).dot(jcs2.Rotation.multVec(zAxis))
        if dot >= 0.0 or dot <= -math.cos(math.radians(10.0)):
            return False

        assembly = self.getAssembly(joint)
        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)
        if not part1 or not part2 or assembly is None:
            return False
        joint.Suppressed = True
        part1Connected = assembly.isPartConnected(part1)
        part2Connected = assembly.isPartConnected(part2)
        joint.Suppressed = False
        if not part2Connected:
            moving_part, moving_jcs = part2, jcs2
        elif not part1Connected:
            moving_part, moving_jcs = part1, jcs1
        else:
            return False

        parts_to_move = [moving_part] + assembly.getDownstreamParts(moving_part, joint)
        if savePlc:
            self.partsMovedByPresolved = {p: p.Placement for p in parts_to_move}
        turn = moving_jcs * App.Placement(App.Vector(), App.Rotation(App.Vector(1, 0, 0), 180))
        transform_plc = turn * moving_jcs.inverse()
        for part in parts_to_move:
            part.Placement = transform_plc * part.Placement
        return True

    def undoPreSolve(self, joint):
        if hasattr(self, "partsMovedByPresolved") and self.partsMovedByPresolved:
            for part, plc in self.partsMovedByPresolved.items():
                if part and hasattr(part, "Placement"):
                    part.Placement = plc
            self.partsMovedByPresolved = {}

            if joint.ViewObject:
                # FCPROJECT-PATCH (2026-09-22): derselbe Schutz wie in redrawJointPlacements()
                # oben - ViewObject.Proxy kann waehrend des Dokument-Neuladens ein truthy
                # Platzhalter-int statt der echten ViewProviderJoint-Instanz sein.
                proxy = joint.ViewObject.Proxy
                if proxy and hasattr(proxy, "redrawJointPlacements"):
                    proxy.redrawJointPlacements(joint)

    def preventParallel(self, joint):
        # Angle and perpendicular joints in the solver cannot handle the situation where both JCS are Parallel
        parallel = self.areJcsZParallel(joint)
        if not parallel:
            return

        assembly = self.getAssembly(joint)

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        # FCPROJECT-PATCH (2026-09-13, siehe solveIfAllowed() oben fuer Begruendung):
        isAssembly = assembly is not None
        if isAssembly:
            part1ConnectedByJoint = assembly.isJointConnectingPartToGround(joint, "Reference1")
            part2ConnectedByJoint = assembly.isJointConnectingPartToGround(joint, "Reference2")
        else:
            part1ConnectedByJoint = False
            part2ConnectedByJoint = True

        if part2ConnectedByJoint:
            self.partMovedByPresolved = part2
            self.presolveBackupPlc = part2.Placement

            # Get the global JCS placement to find a suitable rotation axis (its own X-axis)
            globalJcsPlc = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
            # Transform the local X-axis vector (1,0,0) into the global coordinate system
            rotation_axis = globalJcsPlc.Rotation.multVec(App.Vector(1, 0, 0))

            part2.Placement = UtilsAssembly.applyRotationToPlacementAlongAxis(
                part2.Placement, 10, rotation_axis
            )

        elif part1ConnectedByJoint:
            self.partMovedByPresolved = part1
            self.presolveBackupPlc = part1.Placement

            # Get the global JCS placement to find a suitable rotation axis (its own X-axis)
            globalJcsPlc = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
            # Transform the local X-axis vector (1,0,0) into the global coordinate system
            rotation_axis = globalJcsPlc.Rotation.multVec(App.Vector(1, 0, 0))

            part1.Placement = UtilsAssembly.applyRotationToPlacementAlongAxis(
                part1.Placement, 10, rotation_axis
            )

    def ensureUnconnectedIsSecondRef(self, joint):
        # Several joints are not solving properly if the part connected to ground is not the first.
        # See https://github.com/FreeCAD/FreeCAD/issues/29355 for instance.
        # This function swap the references if possible to avoid those issues.
        assembly = self.getAssembly(joint)
        # FCPROJECT-PATCH (2026-09-13, "geerdetes Teil springt beim Joint-Anlegen" - siehe
        # docs/ARCHITECTURE.md §2.4 und solveIfAllowed() oben fuer die volle Begruendung):
        # "assembly.Type != 'Assembly'" ersetzt durch "assembly is None" - getAssembly() liefert
        # laut eigener Definition nur None oder ein echtes AssemblyObject; die Type-Property wird
        # aber nur einmalig in CommandCreateAssembly.py gesetzt und bleibt bei jeder Baugruppe,
        # die nicht ueber GENAU diesen Befehl entstand, leer. Live reproduziert: liess diese
        # Funktion bei einer voellig normalen, echten Baugruppe silently ohne Tausch zurueckkehren
        # - das nachfolgende matchJCS() entschied dann anhand der (falschen) Auswahlreihenfolge
        # statt der echten Verbindung, welches Teil sich bewegen soll, und ueberschrieb im
        # schlimmsten Fall das Placement eines bereits geerdeten Teils direkt.
        if assembly is None:
            return

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        if not part1 or not part2:
            return

        # Temporarily suppress the joint to avoid evaluating it as a valid connection
        suppressed_backup = joint.Suppressed
        joint.Suppressed = True
        part1Connected = assembly.isPartConnected(part1)
        part2Connected = assembly.isPartConnected(part2)
        joint.Suppressed = suppressed_backup

        # If only part1 is unconnected and part2 is connected, swap references and related properties
        if not part1Connected and part2Connected:
            ref1 = joint.Reference1
            joint.Reference1 = joint.Reference2
            joint.Reference2 = ref1

            plc1 = joint.Placement1
            joint.Placement1 = joint.Placement2
            joint.Placement2 = plc1

            off1 = joint.Offset1
            joint.Offset1 = joint.Offset2
            joint.Offset2 = off1

            det1 = joint.Detach1
            joint.Detach1 = joint.Detach2
            joint.Detach2 = det1

            if activeTask and activeTask.joint == joint:
                activeTask.updateTaskboxFromJoint()

    def areJcsSameDir(self, joint):
        globalJcsPlc1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        globalJcsPlc2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)

        return UtilsAssembly.arePlacementSameDir(globalJcsPlc1, globalJcsPlc2)

    def areJcsZParallel(self, joint):
        globalJcsPlc1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        globalJcsPlc2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)

        return UtilsAssembly.arePlacementZParallel(globalJcsPlc1, globalJcsPlc2)


class ViewProviderJoint:
    def __init__(self, vobj):
        """Set this object to the proxy object of the actual view provider"""

        vobj.Proxy = self

        vobj.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        self.app_obj = vobj.Object

        self.switch_JCS1 = SoSwitchMarker(vobj)
        self.switch_JCS2 = SoSwitchMarker(vobj)
        self.switch_JCS_preview = SoSwitchMarker(vobj)

        self.display_mode = coin.SoType.fromName("SoFCSelection").createInstance()
        self.display_mode.addChild(self.switch_JCS1)
        self.display_mode.addChild(self.switch_JCS2)
        self.display_mode.addChild(self.switch_JCS_preview)
        vobj.addDisplayMode(self.display_mode, "Wireframe")

    def updateData(self, joint, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        # The JCS switches are created in attach(); updateData() can fire on a
        # property change before attach() has run (e.g. during document restore).
        if not hasattr(self, "switch_JCS1"):
            return

        if prop == "Placement1" and hasattr(joint, "Reference1"):
            self.redrawJointPlacement(self.switch_JCS1, joint.Placement1, joint.Reference1)

        if prop == "Placement2" and hasattr(joint, "Reference2"):
            self.redrawJointPlacement(self.switch_JCS2, joint.Placement2, joint.Reference2)

    def redrawJointPlacements(self, joint):
        # Called from AssemblyObject::solve(), which can run before attach() has
        # created the JCS switches (e.g. right after a document restore).
        if not hasattr(self, "switch_JCS1"):
            return

        if not hasattr(joint, "Reference1") or not hasattr(joint, "Reference2"):
            return

        self.redrawJointPlacement(self.switch_JCS1, joint.Placement1, joint.Reference1)
        self.redrawJointPlacement(self.switch_JCS2, joint.Placement2, joint.Reference2)

    def redrawJointPlacement(self, jcs, plc, ref):
        if ref:
            jcs.whichChild = coin.SO_SWITCH_ALL
            self.setJCSPosition(jcs, plc, ref)
        else:
            jcs.whichChild = coin.SO_SWITCH_NONE

    def showPreviewJCS(self, visible, placement=None, ref=None):
        if visible:
            self.switch_JCS_preview.whichChild = coin.SO_SWITCH_ALL
            self.setJCSPosition(self.switch_JCS_preview, placement, ref)
        else:
            self.switch_JCS_preview.whichChild = coin.SO_SWITCH_NONE

    def setJCSPosition(self, jcs, plc, ref):
        assembly = self.app_obj.Proxy.getAssembly(self.app_obj)
        if assembly and ref and plc:
            asm_global_plc = assembly.getGlobalPlacement()
            if asm_global_plc != App.Placement():
                global_plc = UtilsAssembly.getJcsGlobalPlc(plc, ref)
                plc = asm_global_plc.inverse() * global_plc
                ref = None
        jcs.set_marker_placement(plc, ref)

    def setPickableState(self, state: bool):
        """Set JCS selectable or unselectable in 3D view"""
        self.switch_JCS1.setPickableState(state)
        self.switch_JCS2.setPickableState(state)
        self.switch_JCS_preview.setPickableState(state)

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        modes = []
        modes.append("Wireframe")
        return modes

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        if prop == "color_X_axis" or prop == "color_Y_axis" or prop == "color_Z_axis":
            self.switch_JCS1.onChanged(vp, prop)
            self.switch_JCS2.onChanged(vp, prop)
            self.switch_JCS_preview.onChanged(vp, prop)

    def getIcon(self):
        if self.app_obj.JointType == "Fixed":
            return ":/icons/Assembly_CreateJointFixed.svg"
        elif self.app_obj.JointType == "Revolute":
            return ":/icons/Assembly_CreateJointRevolute.svg"
        elif self.app_obj.JointType == "Cylindrical":
            return ":/icons/Assembly_CreateJointCylindrical.svg"
        elif self.app_obj.JointType == "Slider":
            return ":/icons/Assembly_CreateJointSlider.svg"
        elif self.app_obj.JointType == "Ball":
            return ":/icons/Assembly_CreateJointBall.svg"
        elif self.app_obj.JointType == "Distance":
            return ":/icons/Assembly_CreateJointDistance.svg"
        elif self.app_obj.JointType == "Parallel":
            return ":/icons/Assembly_CreateJointParallel.svg"
        elif self.app_obj.JointType == "Perpendicular":
            return ":/icons/Assembly_CreateJointPerpendicular.svg"
        elif self.app_obj.JointType == "Angle":
            return ":/icons/Assembly_CreateJointAngle.svg"
        elif self.app_obj.JointType == "RackPinion":
            return ":/icons/Assembly_CreateJointRackPinion.svg"
        elif self.app_obj.JointType == "Screw":
            return ":/icons/Assembly_CreateJointScrew.svg"
        elif self.app_obj.JointType == "Gears":
            return ":/icons/Assembly_CreateJointGears.svg"
        elif self.app_obj.JointType == "Belt":
            return ":/icons/Assembly_CreateJointPulleys.svg"
        elif self.app_obj.JointType == "Tangent":
            return ":/icons/Assembly_CreateJointTangent.svg"

        return ":/icons/Assembly_CreateJoint.svg"

    def getOverlayIcons(self):
        """
        Return a dictionary of overlay icons.
        Keys are positions from Gui.IconPosition.
        Values are the icon resource names.
        """

        overlays = {}

        assembly = self.app_obj.Proxy.getAssembly(self.app_obj)
        # Assuming Reference1 corresponds to the first part link
        if hasattr(self.app_obj, "Reference1"):
            part = UtilsAssembly.getMovingPart(self.app_obj.Reference1)
            if part is not None and assembly is not None and not assembly.isPartConnected(part):
                overlays[Gui.IconPosition.BottomLeft] = "Part_Detached"

        return overlays

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None

    def setupContextMenu(self, vobj, menu):
        action = menu.addAction(translate("Assembly", "Edit Joint"))
        action.triggered.connect(lambda: self.editJoint(vobj))
        return False

    def doubleClicked(self, vobj):
        return self.editJoint(vobj)

    def editJoint(self, vobj):
        App.ActiveDocument.abortTransaction()  # Close the auto-transaction

        task = Gui.Control.activeTaskDialog()
        if task:
            task.reject()

        assembly = vobj.Object.Proxy.getAssembly(vobj.Object)

        if assembly is None:
            return False

        if UtilsAssembly.activeAssembly() != assembly:
            vobj.Document.setEdit(assembly)

        panel = TaskAssemblyCreateJoint(0, vobj.Object)
        dialog = Gui.Control.showDialog(panel)
        if dialog is not None:
            dialog.setAutoCloseOnTransactionChange(True)
            dialog.setAutoCloseOnDeletedDocument(True)
            dialog.setDocumentName(App.ActiveDocument.Name)

        return True

    def canDelete(self, _obj):
        return True


class RigidGroupJoint:
    def __init__(self, joint, objects_to_rigid_group):
        joint.Proxy = self
        self.joint = joint

        joint.addExtension("App::SuppressibleExtensionPython")

        joint.addProperty(
            "App::PropertyLinkList",
            "ObjectsToRigidGroup",
            "RigidGroup",
            QT_TRANSLATE_NOOP("App::Property", "List of references to compnents to group together"),
        )

        joint.addProperty(
            "App::PropertyPlacementList",
            "RigidPlacements",
            "RigidGroup",
            "Relative placements for restore",
        )

        joint.ObjectsToRigidGroup = objects_to_rigid_group

        joint.setPropertyStatus("RigidPlacements", "Hidden")
        joint.setPropertyStatus("RigidPlacements", "ReadOnly")

        self._write_rigid_placements(joint, [])
        self.updateStoredPositions(joint, True)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def getAssembly(self, joint):
        for obj in joint.InList:
            if obj.isDerivedFrom("Assembly::AssemblyObject"):
                return obj
            elif obj.isDerivedFrom("Assembly::AssemblyLink"):
                return self.getAssembly(obj)
        return None

    def _validMembers(self, fp):
        members = []
        seen = set()

        for obj in getattr(fp, "ObjectsToRigidGroup", ()) or ():
            name = getattr(obj, "Name", None)

            if not obj or not name or name in seen:
                continue

            if not hasattr(obj, "Placement") or obj.getPropertyByName("Placement") is None:
                continue

            seen.add(name)
            members.append(obj)

        return members

    def updateStoredPositions(self, fp, force=False):
        if getattr(self, "_busy", False):
            return

        if not force and (not hasattr(fp, "Suppressed") or not fp.Suppressed):
            App.Console.PrintWarning(
                "Assembly: 'updateStoredPositions' is only available while suppressed.\n"
            )
            return

        members = self._validMembers(fp)
        if len(members) < 2:
            self._write_rigid_placements(fp, [])
            App.Console.PrintError("Assembly: Rigid group needs at least 2 valid components.\n")
            return

        if getattr(fp, "ObjectsToRigidGroup", None) != members:
            self._busy = True
            try:
                fp.ObjectsToRigidGroup = members
            finally:
                self._busy = False

        anchor = members[0]
        anchorPlc = anchor.Placement
        placements = []

        for member in members:
            placements.append(anchorPlc.inverse() * member.Placement)

        self._write_rigid_placements(fp, placements)

        App.Console.PrintMessage("Assembly: Rigid group positions updated.\n")

    def _write_rigid_placements(self, fp, placements):
        self._busy = True
        try:
            fp.setPropertyStatus("RigidPlacements", "-ReadOnly")
            fp.RigidPlacements = placements
            fp.setPropertyStatus("RigidPlacements", "ReadOnly")
        finally:
            self._busy = False

    def restoreFromPlacements(self, fp):
        members = self._validMembers(fp)
        placements = getattr(fp, "RigidPlacements", None) or []
        if len(members) < 2 or len(members) != len(placements):
            App.Console.PrintWarning("Assembly: Rigid group sync broken, skipping restore.\n")
            return

        anchor = members[0]
        anchorPlcNow = anchor.Placement
        for obj, rel in zip(members, placements):
            obj.Placement = anchorPlcNow * rel

    def onChanged(self, fp, prop):
        """Do something when a property has changed"""
        if getattr(self, "_busy", False):
            return

        if prop == "ObjectsToRigidGroup":
            self.updateStoredPositions(fp, True)
            return

        if prop == "Suppressed" and hasattr(fp, "Suppressed") and not fp.Suppressed:
            self._busy = True
            try:
                self.restoreFromPlacements(fp)
                assembly = self.getAssembly(fp)
                if assembly:
                    solveIfAllowed(assembly)
            finally:
                self._busy = False

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        pass


class ViewProviderRigidGroupJoint:
    def __init__(self, vobj):
        vobj.Proxy = self
        vobj.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

    def getIcon(self):
        return ":/icons/Assembly_CreateJointRigidGroup.svg"

    def setupContextMenu(self, vobj, menu):
        action = menu.addAction(App.Qt.translate("Assembly", "Update Stored Positions"))
        action.triggered.connect(lambda: self._updateStoredPositions(vobj.Object))

    def _updateStoredPositions(self, obj):
        if hasattr(obj, "Proxy") and hasattr(obj.Proxy, "updateStoredPositions"):
            obj.Proxy.updateStoredPositions(obj)


################ Grounded Joint object #################


class GroundedJoint:
    def __init__(self, joint, obj_to_ground):
        joint.Proxy = self
        self.joint = joint

        self.createObjectToGroundProperty(joint, obj_to_ground)

    def createObjectToGroundProperty(self, joint, obj_to_ground):
        joint.addProperty(
            "App::PropertyLinkGlobal",
            "ObjectToGround",
            "Ground",
            QT_TRANSLATE_NOOP("App::Property", "The object to ground"),
            locked=True,
        )
        joint.ObjectToGround = obj_to_ground
        self.setReadOnly(joint, True)

    def onDocumentRestored(self, joint):
        self.migrationScript(joint)

        self.setReadOnly(joint, True)

    def migrationScript(self, joint):
        if (
            hasattr(joint, "ObjectToGround")
            and joint.getTypeIdOfProperty("ObjectToGround") == "App::PropertyLink"
        ):
            obj_to_ground = joint.ObjectToGround
            joint.setPropertyStatus("ObjectToGround", "-LockDynamic")
            joint.removeProperty("ObjectToGround")

            self.createObjectToGroundProperty(joint, obj_to_ground)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onChanged(self, joint, prop):
        """Do something when a property has changed"""
        if prop == "ObjectToGround":
            self.setReadOnly(joint, True)

    def onBeforeChange(self, joint, prop):
        if prop == "ObjectToGround":
            self.setReadOnly(joint, False)

    def onDelete(self, joint, args):
        self.setReadOnly(joint, False)
        return True

    def setReadOnly(self, joint, value):
        if hasattr(joint, "ObjectToGround") and joint.ObjectToGround:
            obj = joint.ObjectToGround
            tag = "-ReadOnly"
            if value:
                tag = "ReadOnly"

            propList = obj.PropertiesList
            if "Placement" in propList:
                obj.setPropertyStatus("Placement", tag)
            if "LinkPlacement" in propList:
                obj.setPropertyStatus("LinkPlacement", tag)

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        # App.Console.PrintMessage("Recompute Python Box feature\n")
        pass


class ViewProviderGroundedJoint:
    def __init__(self, obj):
        """Set this object to the proxy object of the actual view provider"""
        obj.Proxy = self

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        app_obj = vobj.Object
        if app_obj is None:
            return
        groundedObj = app_obj.ObjectToGround
        if groundedObj is None:
            return

        self.scaleFactor = 3.0

        lockpadColorInt = Preferences.preferences().GetUnsigned("AssemblyConstraints", 0xCC333300)
        self.lockpadColor = coin.SoBaseColor()
        self.lockpadColor.rgb.setValue(UtilsAssembly.color_from_unsigned(lockpadColorInt))

        self.app_obj = vobj.Object
        app_doc = self.app_obj.Document
        self.gui_doc = Gui.getDocument(app_doc)

        # Create transformation (position and orientation)
        self.transform = coin.SoTransform()
        self.set_lock_position(groundedObj)

        # Create the 2D components of the lockpad: a square and two arcs
        self.square = self.create_square()

        # Creating the arcs (approximated with line segments)
        self.arc = self.create_arc(0, 4, 4, 0, 180)

        self.pick = coin.SoPickStyle()
        self.pick.style.setValue(coin.SoPickStyle.SHAPE_ON_TOP)

        # Assemble the parts into a scenegraph
        self.lockpadSeparator = coin.SoSeparator()
        self.lockpadSeparator.addChild(self.lockpadColor)
        self.lockpadSeparator.addChild(self.square)
        self.lockpadSeparator.addChild(self.arc)

        # Use SoVRMLBillboard to make sure the lockpad always faces the camera
        self.billboard = coin.SoVRMLBillboard()
        self.billboard.addChild(self.lockpadSeparator)

        self.scale = coin.SoType.fromName("SoShapeScale").createInstance()
        self.scale.setPart("shape", self.billboard)
        self.scale.scaleFactor = self.scaleFactor

        self.transformSeparator = coin.SoSeparator()
        self.transformSeparator.addChild(self.transform)
        self.transformSeparator.addChild(self.pick)
        self.transformSeparator.addChild(self.scale)

        # Attach the scenegraph to the view provider
        vobj.addDisplayMode(self.transformSeparator, "Wireframe")

    def create_square(self):
        coords = [
            (-5, -4, 0),
            (5, -4, 0),
            (5, 4, 0),
            (-5, 4, 0),
        ]
        vertices = coin.SoCoordinate3()
        vertices.point.setValues(0, 4, coords)

        squareFace = coin.SoFaceSet()
        squareFace.numVertices.setValue(4)

        square = coin.SoAnnotation()
        square.addChild(vertices)
        square.addChild(squareFace)

        return square

    def create_arc(self, centerX, centerY, radius, startAngle, endAngle):
        coords = []
        for angle in range(
            startAngle, endAngle + 1, 5
        ):  # Increment can be adjusted for smoother arcs
            rad = math.radians(angle)
            x = centerX + math.cos(rad) * radius
            y = centerY + math.sin(rad) * radius
            coords.append((x, y, 0))

        radius = radius * 0.7
        for angle in range(endAngle + 1, startAngle - 1, -5):  # Step backward
            rad = math.radians(angle)
            x = centerX + math.cos(rad) * radius
            y = centerY + math.sin(rad) * radius
            coords.append((x, y, 0))

        vertices = coin.SoCoordinate3()
        vertices.point.setValues(0, len(coords), coords)

        shapeHints = coin.SoShapeHints()
        shapeHints.faceType = coin.SoShapeHints.UNKNOWN_FACE_TYPE

        line = coin.SoFaceSet()
        line.numVertices.setValue(len(coords))

        arc = coin.SoAnnotation()
        arc.addChild(shapeHints)
        arc.addChild(vertices)
        arc.addChild(line)

        return arc

    def set_lock_position(self, groundedObj):
        bBox = groundedObj.ViewObject.getBoundingBox()
        if bBox.isValid():
            pos = bBox.Center
        else:
            pos = groundedObj.Placement.Base

        self.transform.translation.setValue(pos.x, pos.y, pos.z)

    def updateData(self, fp, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        # fp is the handled feature, prop is the name of the property that has changed

        if prop == "Placement" and fp.ObjectToGround:
            self.set_lock_position(fp.ObjectToGround)

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        modes = ["Wireframe"]
        return modes

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        pass

    def getIcon(self):
        return ":/icons/Assembly_ToggleGrounded.svg"

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None

    def canDelete(self, _obj):
        return True


class MakeJointSelGate:
    def __init__(self, taskbox, assembly):
        self.taskbox = taskbox
        self.assembly = assembly

    def allow(self, doc, obj, sub):
        if not sub:
            return False

        objs_names, element_name = UtilsAssembly.getObjsNamesAndElement(obj.Name, sub)

        if self.assembly.Name not in objs_names:
            # Only objects within the assembly.
            return False

        ref = [obj, [sub]]
        sel_obj = UtilsAssembly.getObject(ref)

        if not sel_obj:
            return False

        if UtilsAssembly.isLinkArray(sel_obj):
            return True

        if UtilsAssembly.isLink(sel_obj):
            linked = sel_obj.getLinkedObject()
            if linked == sel_obj:
                return True  # We accept empty links
            sel_obj = linked

        if sel_obj.isDerivedFrom("Part::Feature") or sel_obj.isDerivedFrom("App::Part"):
            return True

        if sel_obj.isDerivedFrom("App::LocalCoordinateSystem") or sel_obj.isDerivedFrom(
            "App::DatumElement"
        ):
            datum = sel_obj
            if datum.isDerivedFrom("App::DatumElement"):
                parent = datum.getParent()
                if parent.isDerivedFrom("App::LocalCoordinateSystem"):
                    datum = parent

            # hasObject() cannot check objects belonging to another document (e.g. a datum
            # reached through an App::Link into a different .FCStd file in multi-document
            # assemblies) and raises FreeCADError in that case - skip the membership/MapMode
            # check then and accept the datum, same as for empty links above.
            if (
                datum.Document is self.assembly.Document
                and self.assembly.hasObject(datum)
                and hasattr(datum, "MapMode")
            ):
                # accept only datum that are not attached
                return datum.MapMode == "Deactivated"

            return True

        return False


activeTask = None


class TaskAssemblyCreateJoint(QtCore.QObject):
    def __init__(self, jointTypeIndex, jointObj=None, subclass=False):
        super().__init__()

        global activeTask
        activeTask = self
        self.blockOffsetRotation = False

        self.assembly = UtilsAssembly.activeAssembly()
        if not self.assembly:
            self.assembly = UtilsAssembly.activePart()
            self.activeType = "Part"
        else:
            self.activeType = "Assembly"
            self.assembly.ensureIdentityPlacements()

        self.doc = self.assembly.Document
        self.gui_doc = Gui.getDocument(self.doc)

        self.view = self.gui_doc.activeView()

        if not self.assembly or not self.view or not self.doc:
            return

        if self.activeType == "Assembly":
            self.assembly.ViewObject.MoveOnlyPreselected = True
            self.assembly.ViewObject.MoveInCommand = False

        # Create a top-level container widget for subclasses of TaskAssemblyCreateJoint
        self.form = QtWidgets.QWidget()

        # Load the joint creation UI and parent it to `self.form`
        self.jForm = Gui.PySideUic.loadUi(":/panels/TaskAssemblyCreateJoint.ui", self.form)

        # Create a layout for `self.form` and add `self.jForm` to it
        layout = QtWidgets.QVBoxLayout(self.form)
        if not subclass:
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
        layout.addWidget(self.jForm)

        self.isolate_modes = ["Transparent", "Wireframe", "Hidden", "Disabled"]
        self.jForm.isolateType.addItems(
            [translate("Assembly", mode) for mode in self.isolate_modes]
        )
        self.jForm.isolateType.currentIndexChanged.connect(self.updateIsolation)

        if self.activeType == "Part":
            self.jForm.setWindowTitle("Match parts")
            self.jForm.jointType.hide()
            self.jForm.isolateType.hide()

        # FCPROJECT-PATCH (2026-11-21): Hinweiszeile fuer das Tangent-Gelenk unter der
        # Auswahlliste (Zelle der Liste durch Liste + Zeile ersetzen).
        self.tangentInfoLabel = QtWidgets.QLabel()
        self.tangentInfoLabel.setWordWrap(True)
        self.tangentInfoLabel.setVisible(False)
        grid = self.jForm.layout()
        list_index = grid.indexOf(self.jForm.featureList) if grid is not None else -1
        if list_index >= 0 and hasattr(grid, "getItemPosition"):
            row, col, rspan, cspan = grid.getItemPosition(list_index)
            grid.removeWidget(self.jForm.featureList)
            box = QtWidgets.QWidget()
            box_layout = QtWidgets.QVBoxLayout(box)
            box_layout.setContentsMargins(0, 0, 0, 0)
            box_layout.addWidget(self.jForm.featureList)
            box_layout.addWidget(self.tangentInfoLabel)
            grid.addWidget(box, row, col, rspan, cspan)
        else:
            layout.addWidget(self.tangentInfoLabel)

        self.jForm.jointType.addItems(TranslatedJointTypes)

        self.jForm.jointType.setCurrentIndex(jointTypeIndex)
        self.jType = JointTypes[self.jForm.jointType.currentIndex()]
        self.jForm.jointType.currentIndexChanged.connect(self.onJointTypeChanged)

        if jointObj:
            Gui.Selection.clearSelection()
            self.creating = False
            self.joint = jointObj
            self.jointName = jointObj.Label
            Gui.ActiveDocument.openCommand("Edit " + self.jointName + " Joint")

            self.updateTaskboxFromJoint()
            self.visibilityBackup = self.joint.Visibility
            self.joint.Visibility = True

        else:
            self.creating = True
            self.jointName = self.jForm.jointType.currentText().replace(" ", "")
            if self.activeType == "Part":
                Gui.ActiveDocument.openCommand("Transform")
            else:
                Gui.ActiveDocument.openCommand("Create " + self.jointName + " Joint")

            self.refs = []
            self.presel_ref = None

            self.createJointObject()
            self.visibilityBackup = False

        # valueChanged is overloaded (double / Base::Quantity) in C++, but PySide6 only exposes
        # the Base::Quantity variant to Python in this build, which it cannot marshal
        # ("parameter 0 of type Base::Quantity cannot be converted") - the slot is never even
        # invoked, so the typed value is silently lost. textChanged is emitted right after the
        # same internal value update (see QuantitySpinBox::updateFromCache) and is a plain
        # QString, so it connects safely; the handlers below ignore the argument anyway and
        # re-read rawValue from the spinbox.
        self.jForm.angleSpinbox.textChanged.connect(self.onAngleChanged)
        self.jForm.distanceSpinbox.textChanged.connect(self.onDistanceChanged)
        self.jForm.distanceSpinbox2.textChanged.connect(self.onDistance2Changed)
        self.jForm.offsetSpinbox.textChanged.connect(self.onOffsetChanged)
        self.jForm.rotationSpinbox.textChanged.connect(self.onRotationChanged)
        bind = Gui.ExpressionBinding(self.jForm.angleSpinbox).bind(self.joint, "Angle")
        bind = Gui.ExpressionBinding(self.jForm.distanceSpinbox).bind(self.joint, "Distance")
        bind = Gui.ExpressionBinding(self.jForm.distanceSpinbox2).bind(self.joint, "Distance2")
        bind = Gui.ExpressionBinding(self.jForm.offsetSpinbox).bind(self.joint, "Offset2.Base.z")
        bind = Gui.ExpressionBinding(self.jForm.rotationSpinbox).bind(
            self.joint, "Offset2.Rotation.Yaw"
        )

        self.jForm.reverseRotCheckbox.setChecked(self.jType == "Gears")
        self.jForm.reverseRotCheckbox.stateChanged.connect(self.reverseRotToggled)

        self.jForm.advancedOffsetCheckbox.stateChanged.connect(self.advancedOffsetToggled)

        self.jForm.offset1Button.clicked.connect(self.onOffset1Clicked)
        self.jForm.offset2Button.clicked.connect(self.onOffset2Clicked)
        self.jForm.PushButtonReverse.clicked.connect(self.onReverseClicked)
        self.jForm.PushButtonRotate90.clicked.connect(self.onRotate90Clicked)

        self.jForm.limitCheckbox1.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox2.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox3.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox4.stateChanged.connect(self.adaptUi)

        # Gleicher valueChanged/Base::Quantity-Marshalling-Bug wie oben - textChanged statt
        # valueChanged verwenden (siehe Kommentar weiter oben).
        self.jForm.limitLenMinSpinbox.textChanged.connect(self.onLimitLenMinChanged)
        self.jForm.limitLenMaxSpinbox.textChanged.connect(self.onLimitLenMaxChanged)
        self.jForm.limitRotMinSpinbox.textChanged.connect(self.onLimitRotMinChanged)
        self.jForm.limitRotMaxSpinbox.textChanged.connect(self.onLimitRotMaxChanged)
        bind = Gui.ExpressionBinding(self.jForm.limitLenMinSpinbox).bind(self.joint, "LengthMin")
        bind = Gui.ExpressionBinding(self.jForm.limitLenMaxSpinbox).bind(self.joint, "LengthMax")
        bind = Gui.ExpressionBinding(self.jForm.limitRotMinSpinbox).bind(self.joint, "AngleMin")
        bind = Gui.ExpressionBinding(self.jForm.limitRotMaxSpinbox).bind(self.joint, "AngleMax")

        self.adaptUi()

        if self.creating:
            # This has to be after adaptUi so that properties default values are adapted
            # if needed. For instance for gears adaptUi will prevent radii from being 0
            # before handleInitialSelection tries to solve.
            self.handleInitialSelection()

        UtilsAssembly.setJointsPickableState(self.doc, False)

        Gui.Selection.addSelectionGate(
            MakeJointSelGate(self, self.assembly), Gui.Selection.ResolveMode.NoResolve
        )
        Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.GreedySelection)

        self.callbackMove = self.view.addEventCallback("SoLocation2Event", self.moveMouse)
        self.callbackKey = self.view.addEventCallback("SoKeyboardEvent", self.KeyboardEvent)

        self.jForm.featureList.installEventFilter(self)

        self.createDeleteAction()

        self.addition_rejected = False

    def accept(self):
        if len(self.refs) != 2:
            App.Console.PrintWarning(
                translate("Assembly", "Select 2 elements from 2 separate parts")
            )
            return False

        self.deactivate()

        if self.activeType == "Assembly":
            self.joint.Visibility = self.visibilityBackup
        else:
            self.joint.Document.removeObject(self.joint.Name)

        cmds = UtilsAssembly.generatePropertySettings(self.joint)
        Gui.doCommand(cmds)

        self.assembly.recompute(True)

        # WORKAROUND (FCProject-Patch, siehe patches/freecad-assembly-jointobject.patch):
        # bei Baugruppen mit dokumentuebergreifenden Referenzen (jedes Bauteil sein eigenes
        # .FCStd-Dokument, per App::Link eingebunden) kann die persistente Element-Referenz
        # (Reference1/Reference2) direkt nach dem ersten Recompute noch nicht aufloesbar sein
        # ("?" im Elementnamen, siehe execute()s "Broken link"-Check oben) - der Joint faellt
        # dadurch in execute() mit einer Exception in den Fehlerzustand und wird von
        # AssemblyObject::getJoints() komplett aus dem Verbindungsgraphen entfernt, wodurch das
        # zweite Bauteil sich danach lautlos nicht mehr ziehen laesst (kein Fehler in der UI).
        # Ein Suppress/Unsuppress-Zyklus zwingt eine erneute Aufloesung, die im zweiten Anlauf
        # i. d. R. gelingt (nur der zweite Recompute-Durchlauf ueber beide Dokumente hinweg
        # scheint die Namensaufloesung "heilen" zu koennen).
        # Bewusst KEIN stiller Fallback: nur ausfuehren, wenn der Fehlerfall tatsaechlich
        # eingetreten ist, und immer eine Konsolen-Meldung dazu - damit das nicht unbemerkt
        # durchlaeuft und man es im Log wiederfindet.
        if self.activeType == "Assembly" and "Invalid" in self.joint.State:
            App.Console.PrintWarning(
                translate(
                    "Assembly",
                    "FCProject-Workaround: Joint '{}' war nach dem Erstellen ungueltig"
                    " (vermutlich dokumentuebergreifende TNP-Referenz) - erzwinge Neuaufloesung"
                    " via Suppress/Unsuppress.\n",
                ).format(self.joint.Label)
            )
            self.joint.Suppressed = True
            self.assembly.recompute(True)
            self.joint.Suppressed = False
            self.assembly.recompute(True)

            if "Invalid" in self.joint.State:
                App.Console.PrintError(
                    translate(
                        "Assembly",
                        "FCProject-Workaround: Neuaufloesung von Joint '{}' fehlgeschlagen -"
                        " bitte Referenzen manuell pruefen!\n",
                    ).format(self.joint.Label)
                )

        Gui.ActiveDocument.commitCommand()

        # FCProject-Patch: Redraw erst hier, NACH dem finalen Commit/Recompute (siehe
        # ausfuehrlicher Kommentar in deactivate()) - macht die von clearIsolate()
        # zurueckgesetzten Bauteile sofort sichtbar, ohne den noch nicht fertig committeten
        # Joint-Zwischenzustand zu zeichnen. Gleiches Muster bereits in
        # CommandCreateSimulation.py verwendet ("Ensure the 3D view is redrawn").
        if self.activeType == "Assembly":
            Gui.updateGui()

        return True

    def reject(self):
        self.deactivate()
        Gui.ActiveDocument.abortCommand()
        self.assembly.recompute(True)

        # FCProject-Patch: siehe Kommentar in accept() - Redraw erst nach dem finalen
        # Recompute, nicht schon in deactivate().
        if self.activeType == "Assembly":
            Gui.updateGui()

        return True

    def autoClosedOnTransactionChange(self):
        self.reject()

    def autoClosedOnDeletedDocument(self):
        global activeTask
        activeTask = None
        Gui.Selection.removeSelectionGate()
        Gui.Selection.removeObserver(self)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
        App.ActiveDocument.abortTransaction()

    def deactivate(self):
        global activeTask
        activeTask = None

        if self.activeType == "Assembly":
            self.assembly.clearUndo()
            self.assembly.ViewObject.MoveOnlyPreselected = False
            self.assembly.ViewObject.MoveInCommand = True

            # FCProject-Patch: Falls der Nutzer die "Isolate"-Anzeige (Transparent/Wireframe/
            # Hidden) waehrend der Joint-Bearbeitung aktiv gelassen hat, statt sie manuell auf
            # "Disabled" zurueckzustellen, blieb Selectable=False auf den nicht isolierten
            # Bauteilen dauerhaft haengen - inklusive Speichern in die Datei, da der
            # Wiederherstellungs-Backup nur im RAM existiert und mit dem Dokument verloren geht.
            # clearIsolate() ist ein sicherer No-Op, wenn keine Isolation aktiv ist (iteriert nur
            # ueber ein ggf. leeres Backup), daher hier unbedingt bei jedem Verlassen des
            # Joint-Dialogs aufrufen statt nur beim manuellen Umschalten auf "Disabled".
            if hasattr(self.assembly.ViewObject, "clearIsolate"):
                self.assembly.ViewObject.clearIsolate()
                # HINWEIS: Der noetige Gui.updateGui()-Redraw (siehe unten in accept()/reject())
                # passiert bewusst NICHT hier, sondern erst ganz am Ende von accept()/reject() -
                # deactivate() laeuft VOR der finalen Commit-/Recompute-Sequenz
                # (generatePropertySettings/recompute in accept(), abortCommand/recompute in
                # reject()). Ein Gui.updateGui() an dieser Stelle pumpt die Qt-Eventqueue sofort
                # durch und kann so einen verfruehten Redraw/Recompute mit dem noch nicht
                # fertig committeten Joint-Zwischenzustand ausloesen - beobachtet als Bauteile,
                # die kurz auf Placement (0,0,0) zurueckspringen.

        Gui.Selection.removeSelectionGate()
        Gui.Selection.removeObserver(self)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
        Gui.Selection.clearSelection()
        self.view.removeEventCallback("SoLocation2Event", self.callbackMove)
        self.view.removeEventCallback("SoKeyboardEvent", self.callbackKey)
        UtilsAssembly.setJointsPickableState(self.doc, True)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()

    def handleInitialSelection(self):
        selection = Gui.Selection.getSelectionEx("*", 0)
        if not selection:
            return
        for sel in selection:
            # If you select 2 solids (bodies for example) within an assembly.
            # There'll be a single sel but 2 SubElementNames.

            if not sel.SubElementNames:
                # no subnames, so its a root assembly itself that is selected.
                Gui.Selection.removeSelection(sel.Object)
                continue

            for sub_name in sel.SubElementNames:
                # We add sub_name twice because the joints references have element name + vertex name
                # and in the case of initial selection, both are the same.

                moving_part, new_sub = UtilsAssembly.getComponentReference(
                    self.assembly, sel.Object, sub_name
                )
                if not moving_part:
                    break

                # Construct the reference using the Component as the root
                ref = [moving_part, [new_sub, new_sub]]

                # Only objects within the assembly.
                if moving_part is None:
                    Gui.Selection.removeSelection(sel.Object, sub_name)
                    continue

                if len(self.refs) == 1 and moving_part == self.getMovingPart(self.refs[0]):
                    # do not select several feature of the same object.
                    self.refs.clear()
                    Gui.Selection.clearSelection()
                    return

                self.refs.append(ref)

        # do not accept initial selection if we don't have 2 selected features
        if len(self.refs) != 2:
            self.refs.clear()
            Gui.Selection.clearSelection()
        else:
            self.updateJoint()

    def createJointObject(self):
        type_index = self.jForm.jointType.currentIndex()

        if self.activeType == "Part":
            self.joint = self.assembly.newObject("App::FeaturePython", "Temporary joint")
        else:
            joint_group = UtilsAssembly.getJointGroup(self.assembly)
            self.joint = joint_group.newObject("App::FeaturePython", "Joint")
            self.joint.Label = self.jointName
            joint_group.purgeTouched()
            self.assembly.purgeTouched()

        Joint(self.joint, type_index)
        ViewProviderJoint(self.joint.ViewObject)
        self.joint.purgeTouched()

    def onJointTypeChanged(self, index):
        self.jType = JointTypes[self.jForm.jointType.currentIndex()]
        self.joint.Proxy.setJointType(self.joint, self.jType)
        self.adaptUi()

    def onAngleChanged(self, quantity):
        self.joint.Angle = self.jForm.angleSpinbox.property("rawValue")

    def onDistanceChanged(self, quantity):
        self.joint.Distance = self.jForm.distanceSpinbox.property("rawValue")

    def onDistance2Changed(self, quantity):
        self.joint.Distance2 = self.jForm.distanceSpinbox2.property("rawValue")

    def onOffsetChanged(self, quantity):
        if self.blockOffsetRotation:
            return

        self.joint.Offset2.Base = App.Vector(0, 0, self.jForm.offsetSpinbox.property("rawValue"))

    def onRotationChanged(self, quantity):
        if self.blockOffsetRotation:
            return

        yaw = self.jForm.rotationSpinbox.property("rawValue")
        ypr = self.joint.Offset2.Rotation.getYawPitchRoll()
        self.joint.Offset2.Rotation.setYawPitchRoll(yaw, ypr[1], ypr[2])

    def onLimitLenMinChanged(self, quantity):
        if self.jForm.limitCheckbox1.isChecked():
            self.joint.LengthMin = self.jForm.limitLenMinSpinbox.property("rawValue")

    def onLimitLenMaxChanged(self, quantity):
        if self.jForm.limitCheckbox2.isChecked():
            self.joint.LengthMax = self.jForm.limitLenMaxSpinbox.property("rawValue")

    def onLimitRotMinChanged(self, quantity):
        if self.jForm.limitCheckbox3.isChecked():
            self.joint.AngleMin = self.jForm.limitRotMinSpinbox.property("rawValue")

    def onLimitRotMaxChanged(self, quantity):
        if self.jForm.limitCheckbox4.isChecked():
            self.joint.AngleMax = self.jForm.limitRotMaxSpinbox.property("rawValue")

    def onReverseClicked(self):
        if self.jType == "Tangent":
            self.joint.Proxy.flipTangentSide(self.joint)
            return
        self.joint.Proxy.flipOnePart(self.joint)

    def onRotate90Clicked(self):
        """Rotate the joint attachment rotation (yaw) by +90 degrees."""
        try:
            cur = self.jForm.rotationSpinbox.property("rawValue")
            if cur is None:
                cur = 0.0
            new_val = math.fmod(cur + 90.0, 360.0)
            self.jForm.rotationSpinbox.setProperty("rawValue", new_val)
        except Exception as e:
            App.Console.PrintError(f"ERROR: failed to increment rotation spinbox: {e}\n")

    def reverseRotToggled(self, val):
        if val:
            self.jForm.jointType.setCurrentIndex(JointTypes.index("Gears"))
        else:
            self.jForm.jointType.setCurrentIndex(JointTypes.index("Belt"))

    def adaptUi(self):
        jType = self.jType

        needAngle = jType in JointUsingAngle
        self.jForm.angleLabel.setVisible(needAngle)
        self.jForm.angleSpinbox.setVisible(needAngle)

        needDistance = jType in JointUsingDistance
        self.jForm.distanceLabel.setVisible(needDistance)
        self.jForm.distanceSpinbox.setVisible(needDistance)
        if needDistance:
            if jType == "Distance" or jType == "Tangent":
                self.jForm.distanceLabel.setText(translate("Assembly", "Distance"))
            elif jType == "Gears" or jType == "Belt":
                self.jForm.distanceLabel.setText(translate("Assembly", "Radius 1"))
            elif jType == "Screw":
                self.jForm.distanceLabel.setText(translate("Assembly", "Thread pitch"))
            else:
                self.jForm.distanceLabel.setText(translate("Assembly", "Pitch radius"))

        needDistance2 = jType in JointUsingDistance2
        self.jForm.distanceLabel2.setVisible(needDistance2)
        self.jForm.distanceSpinbox2.setVisible(needDistance2)
        self.jForm.reverseRotCheckbox.setVisible(needDistance2)

        if jType in JointNoNegativeDistance:
            # Setting minimum to 0.01 to prevent 0 and negative values
            self.jForm.distanceSpinbox.setProperty("minimum", 1e-7)
            if self.jForm.distanceSpinbox.property("rawValue") == 0.0:
                self.jForm.distanceSpinbox.setProperty("rawValue", 1.0)

            if jType == "Gears" or jType == "Belt":
                self.jForm.distanceSpinbox2.setProperty("minimum", 1e-7)
                if self.jForm.distanceSpinbox2.property("rawValue") == 0.0:
                    self.jForm.distanceSpinbox2.setProperty("rawValue", 1.0)
        else:
            self.jForm.distanceSpinbox.setProperty("minimum", float("-inf"))
            self.jForm.distanceSpinbox2.setProperty("minimum", float("-inf"))

        advancedOffset = self.jForm.advancedOffsetCheckbox.isChecked()
        needOffset = jType in JointUsingOffset
        needRotation = jType in JointUsingRotation
        self.jForm.offset1Label.setVisible(advancedOffset)
        self.jForm.offset2Label.setVisible(advancedOffset)
        self.jForm.offset1Button.setVisible(advancedOffset)
        self.jForm.offset2Button.setVisible(advancedOffset)
        self.jForm.offsetLabel.setVisible(not advancedOffset and needOffset)
        self.jForm.offsetSpinbox.setVisible(not advancedOffset and needOffset)
        self.jForm.rotationLabel.setVisible(not advancedOffset and needRotation)
        self.jForm.rotationSpinbox.setVisible(not advancedOffset and needRotation)

        self.jForm.PushButtonReverse.setVisible(jType in JointUsingReverse)
        self.jForm.PushButtonRotate90.setVisible(jType in JointUsingReverse)
        self.updateTangentInfo()

        needLengthLimits = self.usesLengthLimits()
        needAngleLimits = jType in JointUsingLimitAngle
        needLimits = needLengthLimits or needAngleLimits
        self.jForm.groupBox_limits.setVisible(needLimits)

        if needLimits:
            self.joint.EnableLengthMin = self.jForm.limitCheckbox1.isChecked()
            self.joint.EnableLengthMax = self.jForm.limitCheckbox2.isChecked()
            self.joint.EnableAngleMin = self.jForm.limitCheckbox3.isChecked()
            self.joint.EnableAngleMax = self.jForm.limitCheckbox4.isChecked()

            self.jForm.limitCheckbox1.setVisible(needLengthLimits)
            self.jForm.limitCheckbox2.setVisible(needLengthLimits)
            self.jForm.limitLenMinSpinbox.setVisible(needLengthLimits)
            self.jForm.limitLenMaxSpinbox.setVisible(needLengthLimits)

            self.jForm.limitCheckbox3.setVisible(needAngleLimits)
            self.jForm.limitCheckbox4.setVisible(needAngleLimits)
            self.jForm.limitRotMinSpinbox.setVisible(needAngleLimits)
            self.jForm.limitRotMaxSpinbox.setVisible(needAngleLimits)

            if needLengthLimits:
                self.jForm.limitLenMinSpinbox.setEnabled(self.joint.EnableLengthMin)
                self.jForm.limitLenMaxSpinbox.setEnabled(self.joint.EnableLengthMax)
                self.onLimitLenMinChanged(0)  # dummy value
                self.onLimitLenMaxChanged(0)

            if needAngleLimits:
                self.jForm.limitRotMinSpinbox.setEnabled(self.joint.EnableAngleMin)
                self.jForm.limitRotMaxSpinbox.setEnabled(self.joint.EnableAngleMax)
                self.onLimitRotMinChanged(0)
                self.onLimitRotMaxChanged(0)

        self.updateOffsetWidgets()

    def updateOffsetWidgets(self):
        # Makes sure the values in both the simplified and advanced tabs are sync.
        pos = self.joint.Offset1.Base
        self.jForm.offset1Button.setText(f"({pos.x}, {pos.y}, {pos.z})")

        pos = self.joint.Offset2.Base
        self.jForm.offset2Button.setText(f"({pos.x}, {pos.y}, {pos.z})")

        self.blockOffsetRotation = True
        self.jForm.offsetSpinbox.setProperty("rawValue", pos.z)
        # FCPROJECT-PATCH (2026-09-19, "Drehung springt bei 180 Grad" - siehe
        # bugreports/joint-offset-rotation-spinbox-jump/BUGREPORT.md): getYawPitchRoll()[0]
        # liefert den Winkel IMMER kanonisch gewickelt im Bereich (-180, 180] - schreibt man
        # das ungefragt in die Spinbox zurueck, springt die Anzeige schlagartig um 360 Grad,
        # sobald der Nutzer ueber 180 Grad hinausdreht, obwohl die tatsaechliche 3D-Drehung
        # sich vollkommen stetig aendert. Fix: statt des rohen kanonischen Werts denjenigen
        # zu diesem kongruenten Winkel waehlen, der am naechsten am AKTUELL angezeigten
        # Spinbox-Wert liegt (Entpacken relativ zum letzten Anzeigewert, nicht relativ zu
        # einem festen Fenster) - macht die Anzeige fuer den Nutzer durchgehend stetig.
        current_display = self.jForm.rotationSpinbox.property("rawValue")
        canonical_yaw = self.joint.Offset2.Rotation.getYawPitchRoll()[0]
        if current_display is not None:
            continuous_yaw = canonical_yaw + 360.0 * round((current_display - canonical_yaw) / 360.0)
        else:
            continuous_yaw = canonical_yaw
        self.jForm.rotationSpinbox.setProperty("rawValue", continuous_yaw)
        self.blockOffsetRotation = False

    def advancedOffsetToggled(self, on):
        self.adaptUi()
        self.updateOffsetWidgets()

    def onOffset1Clicked(self):
        UtilsAssembly.openEditingPlacementDialog(self.joint, "Offset1")
        self.updateOffsetWidgets()

    def onOffset2Clicked(self):
        UtilsAssembly.openEditingPlacementDialog(self.joint, "Offset2")
        self.updateOffsetWidgets()

    def updateIsolation(self):
        """Isolates the two selected components or clears isolation."""

        if self.activeType != "Assembly":
            return

        isolate_mode = self.jForm.isolateType.currentIndex()

        assembly_vobj = self.assembly.ViewObject

        # If "Disabled" is selected, clear any active isolation and stop.
        if isolate_mode == 3:
            assembly_vobj.clearIsolate()
            return

        if len(self.refs) == 2:
            try:
                # Use a set to handle cases where both refs point to the same object
                parts_to_isolate = {
                    self.getMovingPart(self.refs[0]),
                    self.getMovingPart(self.refs[1]),
                }
                assembly_vobj.isolateComponents(list(parts_to_isolate), isolate_mode)
            except Exception as e:
                App.Console.PrintWarning(f"Could not update isolation: {e}\n")
                assembly_vobj.clearIsolate()
        else:
            assembly_vobj.clearIsolate()

    def updateTaskboxFromJoint(self):
        self.refs = []
        self.presel_ref = None

        ref1 = self.joint.Reference1
        ref2 = self.joint.Reference2

        if UtilsAssembly.isRefValid(ref1, 2):
            self.refs.append(ref1)
            sub1 = UtilsAssembly.addTipNameToSub(ref1)
            Gui.Selection.addSelection(ref1[0].Document.Name, ref1[0].Name, sub1)

        if UtilsAssembly.isRefValid(ref2, 2):
            self.refs.append(ref2)
            sub2 = UtilsAssembly.addTipNameToSub(ref2)
            Gui.Selection.addSelection(ref2[0].Document.Name, ref2[0].Name, sub2)

        self.jForm.angleSpinbox.setProperty("rawValue", self.joint.Angle.Value)
        self.jForm.distanceSpinbox.setProperty("rawValue", self.joint.Distance.Value)
        self.jForm.distanceSpinbox2.setProperty("rawValue", self.joint.Distance2.Value)
        self.jForm.offsetSpinbox.setProperty("rawValue", self.joint.Offset2.Base.z)
        self.jForm.rotationSpinbox.setProperty(
            "rawValue", self.joint.Offset2.Rotation.getYawPitchRoll()[0]
        )

        self.jForm.limitCheckbox1.setChecked(self.joint.EnableLengthMin)
        self.jForm.limitCheckbox2.setChecked(self.joint.EnableLengthMax)
        self.jForm.limitCheckbox3.setChecked(self.joint.EnableAngleMin)
        self.jForm.limitCheckbox4.setChecked(self.joint.EnableAngleMax)
        self.jForm.limitLenMinSpinbox.setProperty("rawValue", self.joint.LengthMin.Value)
        self.jForm.limitLenMaxSpinbox.setProperty("rawValue", self.joint.LengthMax.Value)
        self.jForm.limitRotMinSpinbox.setProperty("rawValue", self.joint.AngleMin.Value)
        self.jForm.limitRotMaxSpinbox.setProperty("rawValue", self.joint.AngleMax.Value)

        self.jForm.jointType.setCurrentIndex(JointTypes.index(self.joint.JointType))
        self.updateJointList()
        self.updateIsolation()

    def updateJoint(self):
        # First we build the listwidget
        self.updateJointList()

        # Then we pass the new list to the joint object
        self.joint.Proxy.setJointConnectors(self.joint, self.refs)

        self.updateIsolation()
        if self.jType == "Tangent":
            # Grenzen nur bei Punkt + Kante: Sichtbarkeit haengt an der Auswahl.
            self.adaptUi()
            self.updateLimits()
        else:
            self.updateTangentInfo()

    def updateTangentInfo(self):
        """FCPROJECT-PATCH (2026-11-21, Nutzer): Tangent-Gelenk - erkannte Paarung bzw. was noch zu
        waehlen ist direkt unter der Auswahlliste; "Umkehren" nur bei einseitigem Kontakt."""
        label = getattr(self, "tangentInfoLabel", None)
        if label is None:
            return
        if self.jType != "Tangent":
            label.setVisible(False)
            return
        names = {"Vertex": "Punkt", "Edge": "Kante", "Face": "Fläche"}
        key = tangentPairKey(self.refs)
        if key in TangentPairTexts:
            text = TangentPairTexts[key]
            if key in TangentOneSidedPairs:
                text += " \"Umkehren\" legt das Teil auf die andere Seite."
        elif len(self.refs) == 1:
            first = names.get(tangentElementType(self.refs[0]), "?")
            allowed = {
                "Punkt": "eine Kante oder Fläche",
                "Kante": "einen Punkt, eine Kante oder eine Fläche",
                "Fläche": "einen Punkt oder eine Kante",
            }.get(first, "ein zweites Element")
            text = f"Gewählt: {first}. Jetzt {allowed} am anderen Teil wählen."
        else:
            text = (
                "Punkt oder Kante an einem Teil und Kante oder Fläche am anderen Teil wählen "
                "(direkt in der 3D-Ansicht)."
            )
        label.setText(text)
        label.setVisible(True)
        self.jForm.PushButtonReverse.setVisible(key in TangentOneSidedPairs)

    def updateJointList(self):
        self.jForm.featureList.clear()
        simplified_names = []
        tooltips = []
        for ref in self.refs:

            sname = UtilsAssembly.getObject(ref).Label

            element_name = UtilsAssembly.getElementName(ref[1][0])
            if element_name != "":
                sname = sname + "." + element_name
            simplified_names.append(sname)

            # FCPROJECT-PATCH (Nutzerwunsch, solver-root-cause-fix): der obige "sname" zeigt nur
            # das Label des Teils + das LETZTE Sub-Element-Segment (z.B. "Halter.Face10" statt
            # "Halter.Pocket.Face10") - bei mehrstufigen PartDesign-Feature-Pfaden oder tief
            # verschachtelten Baugruppen geht dadurch Information verloren, die aber genau bei
            # der Fehlersuche zu Referenz-Problemen wichtig ist (siehe
            # patches/bugreport-fixed-joint-no-coincidence/). Tooltip zeigt deshalb den VOLLEN
            # Pfad (Dokumentname + eindeutiger, Label-unabhaengiger Objekt-Kontext via
            # getContext() + kompletter, nicht gekuerzter Sub-Element-Pfad), mit einem
            # Zeilenumbruch nach jedem Punkt UND nach dem Dokumentnamen-Trenner "#", damit
            # lange Pfade lesbar bleiben.
            full_path = f"{ref[0].Document.Name}#{getContext(ref[0])}"
            if ref[1][0]:
                full_path += f".{ref[1][0]}"
            tooltips.append(full_path.replace("#", "#\n").replace(".", ".\n"))
        self.jForm.featureList.addItems(simplified_names)
        for i, tooltip in enumerate(tooltips):
            self.jForm.featureList.item(i).setToolTip(tooltip)

    def usesLengthLimits(self):
        """Laengengrenzen: Slider/Zylinder; FCPROJECT-PATCH (2026-11-22) auch Tangent mit Punkt +
        Kante (Weg entlang der Kurve ab dem Kurvenanfang)."""
        if self.jType in JointUsingLimitLength:
            return True
        return self.jType == "Tangent" and tangentPairKey(self.refs) == ("Edge", "Vertex")

    def updateLimits(self):
        needLengthLimits = self.usesLengthLimits()
        needAngleLimits = self.jType in JointUsingLimitAngle
        if needLengthLimits:
            if self.jType == "Tangent":
                distance = tangentArcPosition(self.refs) or 0.0
            else:
                distance = UtilsAssembly.getJointDistance(self.joint)
            if (
                not self.jForm.limitCheckbox1.isChecked()
                and self.jForm.limitLenMinSpinbox.property("expression") == ""
            ):
                self.jForm.limitLenMinSpinbox.setProperty("rawValue", distance)
            if (
                not self.jForm.limitCheckbox2.isChecked()
                and self.jForm.limitLenMaxSpinbox.property("expression") == ""
            ):
                self.jForm.limitLenMaxSpinbox.setProperty("rawValue", distance)

        if needAngleLimits:
            angle = UtilsAssembly.getJointXYAngle(self.joint) / math.pi * 180
            if (
                not self.jForm.limitCheckbox3.isChecked()
                and self.jForm.limitRotMinSpinbox.property("expression") == ""
            ):
                self.jForm.limitRotMinSpinbox.setProperty("rawValue", angle)
            if (
                not self.jForm.limitCheckbox4.isChecked()
                and self.jForm.limitRotMaxSpinbox.property("expression") == ""
            ):
                self.jForm.limitRotMaxSpinbox.setProperty("rawValue", angle)

    def moveMouse(self, info):
        if len(self.refs) >= 2 or (
            len(self.refs) == 1
            and (
                not self.presel_ref
                or self.getMovingPart(self.refs[0]) == self.getMovingPart(self.presel_ref)
            )
        ):
            self.joint.ViewObject.Proxy.showPreviewJCS(False)
            if len(self.refs) >= 2:
                self.updateLimits()
            return

        cursor_pos = self.view.getCursorPos()
        cursor_info = self.view.getObjectInfo(cursor_pos)
        # cursor_info example  {'x': 41.515, 'y': 7.449, 'z': 16.861, 'ParentObject': <Part object>, 'SubName': 'Body002.Pad.Face5', 'Document': 'part3', 'Object': 'Pad', 'Component': 'Face5'}

        if (
            not cursor_info
            or not self.presel_ref
            # or cursor_info["SubName"] != self.presel_ref["sub_name"]
            # Removed because they are not equal when hovering a line endpoints.
            # But we don't actually need to test because if there's no preselection then not cursor is None
        ):
            self.joint.ViewObject.Proxy.showPreviewJCS(False)
            return

        ref = self.presel_ref

        # newPos = self.view.getPoint(*info["Position"]) is not OK: it's not pos on the object but on the focal plane
        newPos = App.Vector(cursor_info["x"], cursor_info["y"], cursor_info["z"])
        vertex_name = UtilsAssembly.findElementClosestVertex(ref, newPos)

        ref = UtilsAssembly.addVertexToReference(ref, vertex_name)

        placement = self.joint.Proxy.findPlacement(self.joint, ref, 0)
        self.joint.ViewObject.Proxy.showPreviewJCS(True, placement, ref)
        self.previewJCSVisible = True

    # 3D view keyboard handler
    def KeyboardEvent(self, info):
        if info["State"] == "UP" and info["Key"] == "ESCAPE":
            self.reject()

        if info["State"] == "UP" and info["Key"] == "RETURN":
            self.accept()

    def _removeSelectedItems(self, selected_indexes):
        for index in selected_indexes:
            row = index.row()
            if row < len(self.refs):
                ref = self.refs[row]
                sub = UtilsAssembly.addTipNameToSub(ref)
                Gui.Selection.removeSelection(ref[0], sub)
            else:
                print(f"Row {row} is out of bounds for refs (length: {len(self.refs)})")

    def eventFilter(self, watched, event):
        if self.jForm is not None and watched == self.jForm.featureList:
            if event.type() == QtCore.QEvent.ShortcutOverride:
                if (
                    hasattr(self, "deleteAction")
                    and self.deleteAction.shortcut().matches(event.key())
                    != QtGui.QKeySequence.NoMatch
                ):
                    event.accept()
                    return True
                return False

            elif event.type() == QtCore.QEvent.KeyPress:
                if (
                    hasattr(self, "deleteAction")
                    and self.deleteAction.shortcut().matches(event.key())
                    != QtGui.QKeySequence.NoMatch
                ):
                    self.deleteAction.trigger()
                    return True  # Consume the event

        return super().eventFilter(watched, event)

    def createDeleteAction(self):
        """Create delete action with shortcut"""
        try:
            delete_sequence = Gui.QtTools.deleteKeySequence()
        except AttributeError:
            # fallback to standard key if there is no sequence defined
            delete_sequence = QtGui.QKeySequence(QtCore.Qt.Key_Delete)

        self.deleteAction = QtGui.QAction("Remove", self.jForm)
        self.deleteAction.setShortcut(delete_sequence)

        self.deleteAction.setIcon(
            QtWidgets.QApplication.style().standardIcon(QtWidgets.QStyle.SP_DialogCancelButton)
        )

        self.deleteAction.setShortcutVisibleInContextMenu(True)

        self.jForm.featureList.addAction(self.deleteAction)
        self.jForm.featureList.setContextMenuPolicy(QtCore.Qt.ActionsContextMenu)

        self.deleteAction.triggered.connect(self.deleteSelectedItems)

    def deleteSelectedItems(self):
        """Delete selected items from the feature list - same logic as Delete key in ev filter"""
        selected_indexes = self.jForm.featureList.selectedIndexes()
        self._removeSelectedItems(selected_indexes)

    def getMovingPart(self, ref):
        return UtilsAssembly.getMovingPart(ref)

    # selectionObserver stuff
    def addSelection(self, doc_name, obj_name, sub_name, mousePos):
        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if not comp:
            # Selection was not valid (not inside assembly or logic failed)
            Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
            return

        # Construct the reference using the Component as the root
        ref = [comp, [new_sub]]

        moving_part = self.getMovingPart(ref)

        # Check if the addition is acceptable (we are not doing this in selection gate to let user move objects)
        acceptable = True
        if len(self.refs) >= 2:
            # No more than 2 elements can be selected for basic joints.
            acceptable = False

        for reference in self.refs:
            sel_moving_part = self.getMovingPart(reference)
            if sel_moving_part == moving_part:
                # Can't join a solid to itself. So the user need to select 2 different parts.
                acceptable = False

        # FCPROJECT-PATCH (2026-10-16/18, Tangent-Gelenk): Vertex oder Kante an Kante oder Flaeche.
        if acceptable and self.jType == "Tangent":
            acceptable = self.isTangentSelectionAcceptable(ref)

        if not acceptable:
            self.addition_rejected = True
            Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
            return

        # Selection is acceptable so add it

        mousePos = App.Vector(mousePos[0], mousePos[1], mousePos[2])
        vertex_name = UtilsAssembly.findElementClosestVertex(ref, mousePos)

        # add the vertex name to the reference
        ref = UtilsAssembly.addVertexToReference(ref, vertex_name)

        self.refs.append(ref)
        self.updateJoint()

        # We hide the preview JCS if we just added to the selection
        self.joint.ViewObject.Proxy.showPreviewJCS(False)

    def isTangentSelectionAcceptable(self, ref):
        new_type = tangentElementType(ref)
        taken = [tangentElementType(reference) for reference in self.refs]
        pair = sorted(taken + [new_type])
        valid_pairs = (["Edge", "Vertex"], ["Face", "Vertex"], ["Edge", "Edge"], ["Edge", "Face"])
        if (
            new_type in JointTangentElementTypes
            and len(pair) <= 2
            and (len(pair) < 2 or pair in valid_pairs)
        ):
            return True

        # Hinweis: was angeklickt wurde und was erlaubt ist (Nutzer 2026-11-21: "Hinweis ist
        # unklar").
        names = {"Vertex": "Punkt", "Edge": "Kante", "Face": "Fläche"}
        if not new_type:
            obj = UtilsAssembly.getObject(ref)
            label = obj.Label if obj is not None else "?"
            what = f"das ganze Objekt '{label}' (kein Punkt, keine Kante, keine Fläche)"
        else:
            what = f"eine {names.get(new_type, new_type)}"
        if taken:
            already = " + ".join(names.get(t, t or "?") for t in taken)
            what += f" - schon gewählt: {already}"
        App.Console.PrintWarning(
            f"Tangent-Gelenk: angeklickt wurde {what}. Erlaubt sind Punkt + Kante, Punkt + "
            "Fläche, Kante + Kante oder Kante + Fläche. Bitte direkt in der 3D-Ansicht auf den "
            "Punkt bzw. die Kante oder Fläche klicken.\n"
        )
        return False

    def removeSelection(self, doc_name, obj_name, sub_name, mousePos=None):
        if self.addition_rejected:
            self.addition_rejected = False
            return

        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if not comp:
            return

        for reference in self.refs[:]:
            ref_obj = reference[0]
            ref_element_name = reference[1][0] if len(reference[1]) > 0 else ""

            # match both object and processed element name for precise identification
            if ref_obj == comp and ref_element_name == new_sub:
                self.refs.remove(reference)
                break
        else:
            print("No matching ref found for removal!")

        self.updateJoint()

    def setPreselection(self, doc_name, obj_name, sub_name):
        if not sub_name:
            self.presel_ref = None
            return

        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if not comp:
            return

        self.presel_ref = [comp, [new_sub]]

    def clearSelection(self, doc_name):
        # FCPROJECT-PATCH (9): Gui.Selection ruft diesen Observer-Callback bei JEDEM Leeren der
        # globalen Auswahl auf - unabhaengig vom Grund (Klick auf leeren Raum in der 3D-Ansicht,
        # ein anderes Tree-Element ausgewaehlt, ...). Ohne diese Absicherung wurde ein bereits
        # vollstaendiger Joint (2 gueltige Referenzen, z.B. beim Oeffnen zum Bearbeiten aus
        # updateTaskboxFromJoint() geladen und in der 3D-Ansicht markiert) durch einen einzigen,
        # voellig harmlos wirkenden Klick daneben sofort zerstoert: self.refs wurde geleert und
        # ueber updateJoint() -> setJointConnectors() SOFORT (noch vor OK/Accept) Reference1 und
        # Reference2 auf None geschrieben - lautlos, ohne Bestaetigung. Ein bereits vollstaendiger
        # Pick (>= 2 Referenzen) wird deshalb hier bewusst NICHT durch ein blosses Leeren der
        # globalen Auswahl verworfen. Einzelne Referenzen lassen sich weiterhin gezielt durch
        # erneutes Anklicken abwaehlen (removeSelection()); nur das komplette, unbeabsichtigte
        # Leeren eines bereits fertigen Joints wird ignoriert.
        if len(self.refs) >= 2:
            return
        self.refs.clear()
        self.updateJoint()
