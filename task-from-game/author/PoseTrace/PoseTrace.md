# PoseTrace 1

Use pose recording to inspect a replay. With `-PoseTrace=<file> -PoseSession=<id>`, write UTF-8 JSON
Lines to the requested file. Leave ordinary play unchanged. Use [PoseTrace.h](PoseTrace.h) with C++17
or write the same format directly. The caller owns the file and supplies the replay clock.

Write one row per requested actor per recorded simulation tick, after animation, blending and inverse
kinematics. Use the final pose and camera for that tick. Keep recording through still poses and falls
while the actor remains present. Use the same tick and actor identifiers as the replay. Keep a stable
spawn number for each lifetime and change it when an actor is replaced.

## Row format

Use finite numbers. Identifiers use up to 80 letters (A–Z or a–z), digits, underscores, dots or hyphens.

| Field | Value |
| --- | --- |
| `v` | `1` |
| `session`, `actor` | Recording and actor identifiers |
| `tick`, `spawn` | Nonnegative integers |
| `size` | Viewport `[width, height]` in pixels |
| `projection` | Twelve numbers in row order. Multiply the three rows by `[X,Y,Z,1]` to get `U,V,W`. Pixels are `U/W,V/W` from the top left, Y down. W is positive in front. Include any letterboxing. |
| `joints` | One entry per role, each `[role,parent,kind,source,X,Y,Z,QX,QY,QZ,QW]` |
| `weapon` | `[item,attachmentRole]` for the current attachment, or `["",""]` when empty |
| `action` | `[name,id,style,phase,marker]`. Use an integer id that changes with each new action, an integer style, a phase name and a boolean animation marker. A marker can fire on a miss. |

Map the requested roles to the parts actually used for drawing. Use a unique role per part, a single root
with an empty parent and parent roles that describe the hierarchy. Add intermediate roles as needed.
Use `bone`, `mesh`, `draw` or `point` as the kind. The source is the stable local identifier of the part or
landmark. Update the parent and attachment together on a handoff. Use world centimetres, Z up, and unit
world quaternions in XYZW order. A point without orientation may use the identity quaternion.

## Example

This standalone example records one frame of a hinged pointer with an orthographic camera.

```cpp
#include "PoseTrace.h"
#include <iostream>

int main() {
    const double camera[12] = {0,1,0,400, 0,0,-1,225, 0,0,0,1};
    PoseTrace::Frame row("demo", 0, "dial", 1, 800, 450, camera);
    row.Joint("pivot", "", "mesh", "axle", 0, 0, 0);
    row.Joint("tip", "pivot", "point", "needleEnd", 0, 10, 0);
    row.Action("turn", 1, 0, "active", false);
    if (!row.Good()) return 1;
    std::cout << row.Line();
}
```

For a held item, call `row.Weapon(item, attachmentRole)` with its current identifier and supporting
role. The writer serializes the supplied values. The game still provides the actual hierarchy, transforms
and events.
