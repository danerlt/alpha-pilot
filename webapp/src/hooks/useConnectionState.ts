import { useEffect, useState } from "react";
import { stream, type ConnectionState } from "@/api/stream";

export function useConnectionState(): ConnectionState {
  const [state, setState] = useState<ConnectionState>(stream.connectionState());
  useEffect(() => stream.subscribe("connection.state", setState), []);
  return state;
}
