/** @jsxImportSource hono/jsx */
"use no memo";
import { jsx } from "hono/jsx";
import {
  MapPin as nodeMapPin,
  BellRing as nodeBellRing,
  Briefcase as nodeBriefcase,
  CalendarDays as nodeCalendarDays,
  CalendarPlus as nodeCalendarPlus,
  CalendarSync as nodeCalendarSync,
  Check as nodeCheck,
  ChevronLeft as nodeChevronLeft,
  ChevronRight as nodeChevronRight,
  FileText as nodeFileText,
  Hash as nodeHash,
  House as nodeHouse,
  KeyRound as nodeKeyRound,
  Languages as nodeLanguages,
  Monitor as nodeMonitor,
  Moon as nodeMoon,
  Phone as nodePhone,
  RotateCcw as nodeRotateCcw,
  Save as nodeSave,
  Send as nodeSend,
  SquareArrowOutUpRight as nodeSquareArrowOutUpRight,
  Sun as nodeSun,
  Trash2 as nodeTrash2,
  UserRound as nodeUserRound,
  X as nodeX,
} from "lucide";
function icon(nodes: typeof nodeMoon) {
  return function SymbolIcon({ className }: { className?: string }) {
    return (
      <svg
        width="18"
        height="18"
        className={className}
        aria-hidden="true"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.65"
        stroke-linecap="round"
        stroke-linejoin="round"
      >
        {nodes.map(([name, props]) => jsx(name, props))}
      </svg>
    );
  };
}
export const BellRing = icon(nodeBellRing);
export const Briefcase = icon(nodeBriefcase);
export const CalendarDays = icon(nodeCalendarDays);
export const CalendarPlus = icon(nodeCalendarPlus);
export const CalendarSync = icon(nodeCalendarSync);
export const Check = icon(nodeCheck);
export const ChevronLeft = icon(nodeChevronLeft);
export const ChevronRight = icon(nodeChevronRight);
export const FileText = icon(nodeFileText);
export const Hash = icon(nodeHash);
export const House = icon(nodeHouse);
export const KeyRound = icon(nodeKeyRound);
export const Languages = icon(nodeLanguages);
export const Monitor = icon(nodeMonitor);
export const MapPin = icon(nodeMapPin);
export const Moon = icon(nodeMoon);
export const Phone = icon(nodePhone);
export const RotateCcw = icon(nodeRotateCcw);
export const Save = icon(nodeSave);
export const Send = icon(nodeSend);
export const SquareArrowOutUpRight = icon(nodeSquareArrowOutUpRight);
export const Sun = icon(nodeSun);
export const Trash2 = icon(nodeTrash2);
export const UserRound = icon(nodeUserRound);
export const X = icon(nodeX);
