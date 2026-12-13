import {
  BrainCircuitIcon,
  ChevronsUpDownIcon,
  FlaskConicalIcon,
  GitPullRequestArrowIcon,
  type LucideIcon,
  ListChecksIcon,
  LogOutIcon,
  MonitorIcon,
  MoonIcon,
  ScaleIcon,
  SunIcon,
} from "lucide-react";
import { type ReactNode, useEffect } from "react";
import type { SessionUser } from "@/components/sign-in";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import {
  Menu,
  MenuItem,
  MenuPopup,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubPopup,
  MenuSubTrigger,
  MenuTrigger,
} from "@/components/ui/menu";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { Seal } from "@/components/seal";
import { initials } from "@/lib/format";
import { useMeta } from "@/lib/meta";

export type ScreenId = "queue" | "proposals" | "compliance" | "models";
export type Theme = "light" | "dark" | "system";

export const SCREENS: { id: ScreenId; title: string; permission: string; icon: LucideIcon }[] = [
  { icon: ListChecksIcon, id: "queue", permission: "queue.view", title: "Alert queue" },
  { icon: GitPullRequestArrowIcon, id: "proposals", permission: "proposals.view", title: "Proposed changes" },
  { icon: ScaleIcon, id: "compliance", permission: "compliance.view", title: "Compliance and audit" },
  { icon: BrainCircuitIcon, id: "models", permission: "models.view", title: "Models" },
];

/** The screens a user may open, from the permissions the server gave their role. */
export function screensFor(can: string[]) {
  return SCREENS.filter((s) => can.includes(s.permission));
}

/** Screens already on live data (Phase 6). The others still show the snapshot and say so in the header. */
const LIVE: ScreenId[] = ["queue", "proposals", "compliance", "models"];

export type Counts = Partial<Record<ScreenId, number>>;

/** Badges before a screen has loaded: none. Each count arrives when its screen loads its data. */
export const INITIAL_COUNTS: Counts = {};

/** On phones the sidebar is a sheet: close it when someone else signs in. */
function CloseSheetOn({ value }: { value: string }) {
  const { setOpenMobile } = useSidebar();
  useEffect(() => setOpenMobile(false), [value, setOpenMobile]);
  return null;
}

function ScreenNav({
  screens,
  screen,
  onScreen,
  badges,
}: {
  screens: ReturnType<typeof screensFor>;
  screen: ScreenId;
  onScreen: (s: ScreenId) => void;
  badges: Counts;
}) {
  const { setOpenMobile } = useSidebar();
  return screens.map((s) => (
    <SidebarMenuItem key={s.id}>
      <SidebarMenuButton
        isActive={s.id === screen}
        onClick={() => {
          onScreen(s.id);
          setOpenMobile(false);
        }}
        tooltip={s.title}
      >
        <s.icon aria-hidden="true" />
        <span>{s.title}</span>
      </SidebarMenuButton>
      {badges[s.id] ? <SidebarMenuBadge>{badges[s.id]}</SidebarMenuBadge> : null}
    </SidebarMenuItem>
  ));
}

export function AppShell({
  user,
  screen,
  onScreen,
  can,
  onSignOut,
  theme,
  onTheme,
  badges,
  actions,
  children,
}: {
  user: SessionUser;
  screen: ScreenId;
  onScreen: (s: ScreenId) => void;
  can: string[];
  onSignOut: () => void;
  theme: Theme;
  onTheme: (t: Theme) => void;
  badges: Counts;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const screens = screensFor(can);
  const { demo } = useMeta();
  const current = SCREENS.find((s) => s.id === screen);

  return (
    <SidebarProvider>
      <CloseSheetOn value={user.name} />
      <Sidebar collapsible="icon">
        <SidebarHeader>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton size="lg" tooltip="Sentinel">
                <Seal className="-ms-1" seed="sentinel" size={34} value={0.55} />
                <div className="grid flex-1 text-left leading-tight">
                  <span className="truncate font-medium text-body tracking-[-0.02em]">Sentinel</span>
                  <span className="eyebrow truncate">AML compliance</span>
                </div>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                <ScreenNav badges={badges} onScreen={onScreen} screen={screen} screens={screens} />
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <Menu>
                <MenuTrigger render={<SidebarMenuButton size="lg" />}>
                  <Avatar className="size-8 rounded-full">
                    <AvatarFallback className="rounded-full bg-pulse font-medium text-micro text-pulse-ink">
                      {initials(user.name)}
                    </AvatarFallback>
                  </Avatar>
                  <div className="grid flex-1 text-left leading-tight">
                    <span className="truncate font-medium">{user.name}</span>
                    <span className="truncate text-muted-foreground text-xs">{user.title}</span>
                  </div>
                  <ChevronsUpDownIcon aria-hidden="true" className="ms-auto" />
                </MenuTrigger>
                <MenuPopup align="start" side="top">
                  <MenuSub>
                    <MenuSubTrigger>
                      {theme === "dark" ? <MoonIcon aria-hidden="true" /> : <SunIcon aria-hidden="true" />}
                      Theme
                    </MenuSubTrigger>
                    <MenuSubPopup>
                      <MenuRadioGroup onValueChange={(v) => onTheme(v as Theme)} value={theme}>
                        <MenuRadioItem closeOnClick value="light">
                          <span className="col-start-2 flex items-center gap-2">
                            <SunIcon aria-hidden="true" />
                            Light
                          </span>
                        </MenuRadioItem>
                        <MenuRadioItem closeOnClick value="dark">
                          <span className="col-start-2 flex items-center gap-2">
                            <MoonIcon aria-hidden="true" />
                            Dark
                          </span>
                        </MenuRadioItem>
                        <MenuRadioItem closeOnClick value="system">
                          <span className="col-start-2 flex items-center gap-2">
                            <MonitorIcon aria-hidden="true" />
                            System
                          </span>
                        </MenuRadioItem>
                      </MenuRadioGroup>
                    </MenuSubPopup>
                  </MenuSub>
                  <MenuSeparator />
                  <MenuItem onClick={onSignOut}>
                    <LogOutIcon aria-hidden="true" />
                    Sign out
                  </MenuItem>
                </MenuPopup>
              </Menu>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>
      <SidebarInset className="min-w-0">
        <header className="glass sticky top-0 z-10 flex h-14 shrink-0 items-center gap-3 border-b px-4 shadow-none!">
          <SidebarTrigger className="-ms-1" />
          <Separator className="h-4" orientation="vertical" />
          <h1 className="text-h3">{current?.title}</h1>
          <div className="ms-auto flex items-center gap-3">
            {actions}
            {demo && (
              <span
                className="eyebrow inline-flex items-center gap-2 rounded-full border border-warning/40 bg-warning-soft px-3 py-1 text-warning"
                title="A separate copy with invented watcher proposals. Nothing here touches the real records."
              >
                <FlaskConicalIcon aria-hidden="true" className="size-3.5" />
                Demo copy
              </span>
            )}
            {!LIVE.includes(screen) && (
              <span className="eyebrow hidden items-center gap-2 rounded-full border px-3 py-1 md:inline-flex">
                <span aria-hidden="true" className="size-1.5 animate-breathe rounded-full bg-pulse" />
                Sample data, 29 Nov snapshot
              </span>
            )}
          </div>
        </header>
        <div className="min-w-0 flex-1">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  );
}
