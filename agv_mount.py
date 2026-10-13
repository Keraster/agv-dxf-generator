"""Container mount measured from the supplied M3D: 100 square, 10 base, 4 ribs.

Gap is between inner faces. Height is above the 10 mm mount plate.
The QR face lies on Z=0; the separately assignable mount starts above the QR.
"""
from shapely.geometry import box
from shapely.ops import unary_union


def mount_profile(settings):
    z=settings.base_thickness+settings.white_thickness
    a=50-settings.mount_gap/2; b=50+settings.mount_gap/2
    return unary_union([box(0,z,100,z+10),box(a-4,z+10,a,z+10+settings.mount_height),
                        box(b,z+10,b+4,z+10+settings.mount_height)])


def mount_mesh(settings):
    from agv_3d import extrude, Mesh
    mesh=extrude(mount_profile(settings),0,100)
    return Mesh(mesh.vertices[:,[2,0,1]],mesh.faces.copy())


def mount_solid(settings):
    from agv_step import solid_part
    from OCP.gp import gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    transform=gp_Trsf(); transform.SetValues(0,0,1,0,1,0,0,0,0,1,0,0)
    return BRepBuilderAPI_Transform(solid_part(mount_profile(settings),0,100),transform,True).Shape()


def part_specs(settings):
    specs=[('BLACK_BASE','BLACK',(0.,0.,0.)),('WHITE_PATTERN','WHITE',(1.,1.,1.))]
    if settings.fill_voids: specs.append(('BLACK_FILL','FILL',(0.,0.,0.)))
    if settings.container_mode: specs.append(('MOUNT','MOUNT',(.95,.45,.12)))
    return specs
