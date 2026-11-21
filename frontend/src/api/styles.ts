import { useQuery } from "@tanstack/react-query";
import { api, del, patch, post } from "./client";

export type SubtitleMode = "sentence" | "word_highlight";

export interface SubtitleStyleItem {
  id: number;
  name: string;
  is_builtin: boolean;
  mode: SubtitleMode;
  font_family: string;
  font_size: number;
  primary_color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  uppercase: boolean;
  max_words_per_line: number;
  max_chars_per_line: number;
  position_pct: number;
}

export interface SubtitleStyleCreateInput {
  name: string;
  source_style_id?: number;
  mode?: SubtitleMode;
  font_family?: string;
  font_size?: number;
  primary_color?: string;
  highlight_color?: string;
  outline_color?: string;
  outline_width?: number;
  uppercase?: boolean;
  max_words_per_line?: number;
  max_chars_per_line?: number;
  position_pct?: number;
}

export type SubtitleStylePatchInput = Partial<Omit<SubtitleStyleCreateInput, "source_style_id">>;

export const subtitleStylesKey = ["subtitle-styles"] as const;

export function useSubtitleStyles() {
  return useQuery({
    queryKey: subtitleStylesKey,
    queryFn: () => api<{ items: SubtitleStyleItem[] }>("/subtitle-styles"),
    staleTime: 60_000,
  });
}

export const createSubtitleStyle = (body: SubtitleStyleCreateInput) =>
  post<SubtitleStyleItem>("/subtitle-styles", body);

export const patchSubtitleStyle = (id: number, body: SubtitleStylePatchInput) =>
  patch<SubtitleStyleItem>(`/subtitle-styles/${id}`, body);

export const deleteSubtitleStyle = (id: number) =>
  del<{ deleted: boolean }>(`/subtitle-styles/${id}`);
