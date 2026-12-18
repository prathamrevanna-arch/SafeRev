import type { LayoutDocument } from "../contracts/schema";
export default {
  study: {
    preset: "custom",
    travel: 30.0,
    dead: 6.0,
    distance: 15.0,
    radius: 2.0,
    area: 12.0,
    span: 4.0,
    wall_limit: 2.0,
    minimum: 1.8,
    offset: 0.1,
    exclude: [],
    extinguishers: [[12.0, 2.0]],
    heads: [
      [1.0, 1.0],
      [1.0, 3.0],
      [3.0, 1.0],
      [3.0, 3.0],
      [11.0, 1.0],
      [11.0, 3.0],
      [13.0, 1.0],
      [5.5, 2.0],
      [8.5, 2.0],
      [13.0, 3.0],
    ],
  },
  layout_version_id: "demo-protection-A",
  version_label: "A",
  units: "m",
  source_units: "m",
  unit_resolution_status: "DECLARED",
  transform: {
    scale_factor_to_m: 1.0,
    origin_offset_m: [0.0, 0.0],
    rotation_deg: 0.0,
    is_mirrored: false,
  },
  bounds: [0.0, 0.0, 14.0, 4.0],
  elements: [
    {
      id: "ROOM-01",
      type: "room",
      geometry: {
        kind: "polygon",
        coordinates: [
          [
            [0, 0],
            [4, 0],
            [4, 4],
            [0, 4],
            [0, 0],
          ],
        ],
      },
      properties: { occupiable: true, name: "Room 1" },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "CORR-01",
      type: "corridor",
      geometry: {
        kind: "polygon",
        coordinates: [
          [
            [4, 1],
            [10, 1],
            [10, 3],
            [4, 3],
            [4, 1],
          ],
        ],
      },
      properties: {
        spine: [
          [4.0, 2.0],
          [10.0, 2.0],
        ],
        name: "Main corridor",
      },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "ROOM-02",
      type: "room",
      geometry: {
        kind: "polygon",
        coordinates: [
          [
            [10, 0],
            [14, 0],
            [14, 4],
            [10, 4],
            [10, 0],
          ],
        ],
      },
      properties: { occupiable: true, name: "Room 2" },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "DOOR-01",
      type: "door",
      geometry: {
        kind: "linestring",
        coordinates: [
          [4, 1.5],
          [4, 2.5],
        ],
      },
      properties: { width_m: 1.0, connects: ["ROOM-01", "CORR-01"] },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "DOOR-02",
      type: "door",
      geometry: {
        kind: "linestring",
        coordinates: [
          [10, 1.5],
          [10, 2.5],
        ],
      },
      properties: { width_m: 1.0, connects: ["CORR-01", "ROOM-02"] },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "EXIT-01",
      type: "exit",
      geometry: { kind: "point", coordinates: [10, 2] },
      properties: { name: "Exit" },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "ROUTE-01",
      type: "exit_route",
      geometry: {
        kind: "polygon",
        coordinates: [
          [
            [7, 1],
            [10, 1],
            [10.5, 3],
            [7, 3],
            [7, 1],
          ],
        ],
      },
      properties: { name: "Exit access route" },
      source_ref: { format: "json", confidence: 1.0 },
    },
    {
      id: "FURN-012",
      type: "furniture",
      geometry: {
        kind: "polygon",
        coordinates: [
          [
            [1, 1],
            [2, 1],
            [2, 2],
            [1, 2],
            [1, 1],
          ],
        ],
      },
      properties: { movable: true, name: "Storage cabinet" },
      source_ref: { format: "json", confidence: 1.0 },
    },
  ],
  warnings: [],
} satisfies LayoutDocument;
