import { createContext, useContext } from "react";
import type { Meta } from "@/lib/api";

/** The signed-in user's meta, provided once by the signed-in view so screens never see it missing. */
export const MetaContext = createContext<Meta | null>(null);

export function useMeta(): Meta {
  const meta = useContext(MetaContext);
  if (!meta) throw new Error("useMeta is only for screens inside the signed-in view");
  return meta;
}
