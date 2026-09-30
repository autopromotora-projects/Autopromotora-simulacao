import { setupServer } from "msw/node";

export const server = setupServer();
export const url = (path: string) => `${location.origin}/api/${path}`;
