import type { ApiError } from "@/lib/api";

/** An error from dna-api, shown in the page: its detail says what to change. */
export default function ApiProblem({ error }: { error: ApiError | { title: string; message: string } }) {
  return (
    <div className="problem" role="alert">
      <strong>{error.title}</strong>
      <div>{error.message}</div>
    </div>
  );
}
