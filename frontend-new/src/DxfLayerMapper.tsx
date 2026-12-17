import type { DxfInspection, DxfElementType } from "./api";
interface StagedDxf {
  inspection: DxfInspection;
}
const elementTypes: DxfElementType[] = [
  "wall",
  "room",
  "corridor",
  "door",
  "furniture",
  "equipment",
  "exit",
  "exit_route",
];
export function DxfLayerMapper({
  label,
  staged,
  mapping,
  onMapping,
  unitScale,
  onUnitScale,
  disabled,
}: {
  label: "Plan A" | "Plan B";
  staged: StagedDxf;
  mapping: Record<string, string>;
  onMapping: (name: string, value: string) => void;
  unitScale: string;
  onUnitScale: (value: string) => void;
  disabled: boolean;
}) {
  const { inspection } = staged;
  const unitInputId = label === "Plan A" ? "unit-scale-a" : "unit-scale-b";
  const requiredLayers = inspection.layers.filter(
    (layer) => layer.requires_mapping,
  );
  const guesses = requiredLayers
    .map((layer) => {
      const tokens = layer.name.toLowerCase().split(/[^a-z]+/);
      const hits = elementTypes.filter(
        (t) =>
          tokens.includes(t) ||
          tokens.includes(t + "s") ||
          (t === "door" && tokens.includes("dr")) ||
          (t === "room" && tokens.includes("rm")),
      );
      return { name: layer.name, type: hits.length === 1 ? hits[0] : null };
    })
    .filter((g) => g.type && !mapping[g.name]);
  const hasMissingMapping = requiredLayers.some(
    (layer) => !mapping[layer.name],
  );
  const scaleValue = unitScale.trim()
    ? Number(unitScale)
    : inspection.meters_per_unit;
  const invalidScale =
    scaleValue === null || !Number.isFinite(scaleValue) || scaleValue <= 0;
  return (
    <section className="dxf-mapper" aria-label={label + " DXF inspection"}>
      <div className="dxf-mapper-head">
        <div>
          <strong>{label}</strong>
          <span>{inspection.filename}</span>
        </div>
        <span>
          {inspection.entity_count} entities / {inspection.layers.length} layers
        </span>
      </div>
      <p className="dxf-unit-summary">
        Drawing units: {inspection.source_unit_name ?? "unrecognized"}
        {inspection.meters_per_unit
          ? " / detected scale " + inspection.meters_per_unit + " m per unit"
          : " / set the scale below"}
        .
      </p>
      <label className="unit-scale-control" htmlFor={unitInputId}>
        Meters per drawing unit
        <input
          id={unitInputId}
          type="number"
          min="0.0000001"
          step="any"
          inputMode="decimal"
          value={unitScale}
          onChange={(event) => onUnitScale(event.target.value)}
          placeholder={
            inspection.meters_per_unit
              ? String(inspection.meters_per_unit)
              : "Required when units are unknown"
          }
          disabled={disabled}
          aria-describedby={unitInputId + "-help"}
        />
      </label>
      <p id={unitInputId + "-help"} className="field-help">
        {inspection.meters_per_unit
          ? "Leave blank to use the drawing's detected unit scale. Enter a value only to override it."
          : "Enter the real scale for this drawing, such as 0.001 for millimeters."}
      </p>
      {guesses.length > 0 && (
        <div className="sr-options">
          <button
            disabled={disabled}
            onClick={() => guesses.forEach((g) => onMapping(g.name, g.type!))}
          >
            Suggest layer types ({guesses.length})
          </button>
          Check each suggestion before importing.
        </div>
      )}
      {requiredLayers.length > 0 ? (
        <div className="layer-map-list">
          <p>
            Map supported drawing layers to plan elements. Choose “Skip layer”
            for content to leave out.
          </p>
          {requiredLayers.map((layer) => (
            <label className="layer-map-row" key={layer.name}>
              <span>
                <b>{layer.name}</b>
                <small>
                  {Object.entries(layer.entity_counts)
                    .map(([name, count]) => name + " " + count)
                    .join(" / ")}
                </small>
              </span>
              <select
                value={mapping[layer.name] ?? ""}
                onChange={(event) => onMapping(layer.name, event.target.value)}
                disabled={disabled}
                aria-label={"Map layer " + layer.name}
              >
                <option value="">Choose a type</option>
                <option value="__skip">Skip layer</option>
                {elementTypes.map((type) => (
                  <option key={type} value={type}>
                    {type.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      ) : (
        <p className="field-help">
          No supported drawing layers need mapping. Import may be blocked if no
          usable plan geometry is found.
        </p>
      )}
      {hasMissingMapping && (
        <p className="field-warning" role="status">
          Choose a plan type or explicitly skip each supported layer before
          importing.
        </p>
      )}
      {invalidScale && (
        <p className="field-warning" role="status">
          Enter a positive scale in meters per drawing unit.
        </p>
      )}
      {inspection.warnings.length > 0 && (
        <details className="dxf-warnings">
          <summary>Inspection notes / {inspection.warnings.length}</summary>
          <ul>
            {inspection.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function mappedDxfLayers(
  staged: StagedDxf,
  mapping: Record<string, string>,
): Partial<Record<string, DxfElementType>> {
  const result: Record<string, DxfElementType> = {};
  for (const layer of staged.inspection.layers) {
    const value = mapping[layer.name];
    if (value && value !== "__skip")
      result[layer.name] = value as DxfElementType;
  }
  return result;
}
