import { createContext, useContext, type ComponentType } from 'react';
import type { RequestAPI, Selection } from './client';
type Session = {
  api: RequestAPI;
  thread: string;
  drafts: Map<string, string>;
  select: (id?: string) => void;
  sent: (title: string) => void;
  refresh: () => void;
  reference?: Selection;
  setReference: (ref?: Selection) => void;
  canReference: boolean;
  connections: boolean;
  openPicker: () => void;
  openTeam?: () => void;
  go: (path: string) => void;
};
export const SessionContext = createContext<Session | null>(null);
export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw Error('Missing workbench session');
  return session;
}

type Settings = {
  tool: ComponentType<{ name: string; result?: string; toolCallId: string }>;
  suggestions: string[];
  error: string;
  prepare: () => boolean;
};
export const ConversationSettings = createContext<Settings | null>(null);
