import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

export interface FsEntry {
  name: string;
  path: string;
  type: "dir" | "file";
  size: number | null;
  modified_at: string | null;
}

export interface FsListResponse {
  path: string;
  parent: string | null;
  entries: FsEntry[];
}

export const MAX_LOCAL_FILE_BYTES = 20_000_000_000;

export function useFsList(path: string, enabled: boolean) {
  return useQuery({
    queryKey: ["fs", "list", path],
    queryFn: () =>
      api<FsListResponse>(path ? `/fs/list?path=${encodeURIComponent(path)}` : "/fs/list"),
    enabled,
  });
}
