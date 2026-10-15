# Third-party notices

AGV DXF Generator includes unmodified third-party runtime components. Their
copyright and license notices are collected in the licenses directory.

Projects and source distributions:

- Python: https://www.python.org/downloads/source/
- PySide6 / Shiboken6 / Qt: https://code.qt.io/cgit/pyside/pyside-setup.git/ and https://code.qt.io/cgit/qt/
- ezdxf: https://github.com/mozman/ezdxf
- ZXing-C++ (with its barcode writing backend): https://github.com/zxing-cpp/zxing-cpp
- NumPy: https://github.com/numpy/numpy
- fontTools: https://github.com/fonttools/fonttools
- pyparsing: https://github.com/pyparsing/pyparsing

The application source and rebuild script are supplied in source/. The program
does not restrict modification or debugging of the included open-source libraries.
Windows system fonts are loaded from the user's Windows installation and are not
redistributed. Barcode patterns are generated locally from the requested data.

Shapely and its GEOS runtime are used for polygon operations.
Sources: https://github.com/shapely/shapely and https://libgeos.org/

Build component versions:

- PySide6_Essentials 6.11.1
- PySide6 6.11.1
- shiboken6 6.11.1
- ezdxf 1.4.4
- zxing-cpp 3.1.1
- numpy 2.4.6
- shapely 2.1.2
- fonttools 4.66.1
- pyparsing 3.3.3
- typing_extensions 4.15.0
- Jinja2 3.1.6
- MarkupSafe 3.0.3
- lxml 6.1.1
- psutil 7.2.2
- charset_normalizer 3.5.1

STEP export: OCP 8.0.1.0.0 (Apache-2.0), Open CASCADE 8.0.1 (LGPL-2.1 with OCCT exception).
Sources: https://github.com/CadQuery/OCP and https://github.com/Open-Cascade-SAS/OCCT/tree/V8_0_1 .
The corresponding license texts are in licenses/OCP-OCCT.

Bambu Studio H2D Pro / Generic PLA profile data derived from bundled system profiles in Bambu Studio 02.08.02.61 (AGPL-3.0). Source: https://github.com/bambulab/BambuStudio/tree/master/resources/profiles/BBL . Modified for label quality and material assignment; no user project data included. License: licenses/BambuStudio/LICENSE.txt.
