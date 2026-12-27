import { useRef } from "react";
import { api } from "./api";

export async function prepareIfc(
  projectId: string,
  profileId: string,
  file: File,
) {
  const savedB = await api.importIfc(projectId, file);
  return {
    projectId,
    profileId,
    savedA: null,
    savedB,
    layoutB: savedB.layout,
    warnings: savedB.warnings,
  };
}

export function IfcUpload({
  disabled,
  onFile,
}: {
  disabled: boolean;
  onFile: (file: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        hidden
        type="file"
        accept=".ifc"
        ref={input}
        disabled={disabled}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) onFile(file);
        }}
      />
      <button
        type="button"
        disabled={disabled}
        onClick={() => input.current?.click()}
      >
        Import IFC
      </button>
    </>
  );
}
