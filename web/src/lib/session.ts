import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, type Meta, type PublicFacts } from "@/lib/api";

export const SESSION = ["session"] as const;

/** The signed-in user's meta, or null and why (null when they simply have not signed in). */
export interface SessionState {
  meta: Meta | null;
  notice: string | null;
}

export const signedOut = (notice: string | null = null): SessionState => ({ meta: null, notice });

export function useSession() {
  return useQuery({
    queryFn: async (): Promise<SessionState> => {
      try {
        return { meta: await api<Meta>("/session"), notice: null };
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return signedOut(e.reason === "missing" ? null : e.message);
        throw e;
      }
    },
    queryKey: SESSION,
    retry: false,
    staleTime: 60_000, // a refocused tab rechecks, so an expired session shows promptly
  });
}

export function usePublicFacts() {
  return useQuery({ queryFn: () => api<PublicFacts>("/public"), queryKey: ["public"], retry: false });
}

export function useSignIn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; password: string }) => api<Meta>("/session", { body, method: "POST" }),
    onSuccess: (meta) => {
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
      qc.setQueryData(SESSION, { meta, notice: null } satisfies SessionState);
    },
  });
}

export function useSignOut() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/session", { method: "DELETE" }),
    onSettled: () => {
      qc.clear();
      qc.setQueryData(SESSION, signedOut());
    },
  });
}
