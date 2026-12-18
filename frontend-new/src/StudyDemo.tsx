import earlier from "./exampleA";
import current from "./exampleB";
import { api } from "./api";
export async function examplePlans(profileId: string) {
  const project = await api.createProject(
    "SafeRev · Two-room example",
    profileId,
  );
  const projectId = project.project_id;
  const savedA = await api.upload(projectId, "A", earlier);
  const savedB = await api.upload(projectId, "B", current);
  return {
    projectId,
    profileId,
    savedA,
    savedB,
    layoutB: current,
    warnings: [...savedA.warnings, ...savedB.warnings],
  };
}
