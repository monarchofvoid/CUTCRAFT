/// <reference types="vite/client" />

declare function $(id: string): HTMLElement | null;

export {};

declare global {
  interface Window {
    store: any;
    Player: any;
    bus: any;
    router: any;
    formatTime: (ms: number) => string;
    TL: any;
    xOf: (ms: number) => number;
    msOf: (px: number) => number;
    tlPlaced: any[];
    layoutPlan: (p: any) => any[];
    clipLen: (c: any) => number;
    placedAt: (placed: any[], t: number) => any;
    tlToSrc: (it: any, t: number) => number;
  }
}
