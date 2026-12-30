import {
  MenuTrigger,
  Popover,
  Menu,
  MenuItem,
  Separator,
  Heading,
} from "react-aria-components";
import { cn } from "@/lib/utils";

function DropdownMenu(props) {
  return <MenuTrigger data-slot="dropdown-menu" {...props} />;
}

function DropdownMenuTrigger(props) {
  return <>{props.children}</>;
}

function DropdownMenuContent({ className, ...props }) {
  return (
    <Popover
      unmountOnExit
      data-slot="dropdown-menu-content"
      className={cn(
        "min-w-32 origin-(--trigger-anchor-point) overflow-hidden rounded-md border bg-popover p-0 text-popover-foreground shadow-md entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0 exiting:zoom-out-95",
        className,
      )}
    >
      <Menu
        className={cn("max-h-(--popover-available-height) overflow-y-auto p-1 outline-none", className)}
        {...props}
      />
    </Popover>
  );
}

function DropdownMenuItem({ className, ...props }) {
  return (
    <MenuItem
      data-slot="dropdown-menu-item"
      className={cn(
        "relative flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none transition-colors data-[focused]:bg-accent data-[focused]:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
        className,
      )}
      {...props}
    />
  );
}

function DropdownMenuLabel({ className, ...props }) {
  return (
    <Heading
      data-slot="dropdown-menu-label"
      className={cn("px-2 py-1.5 text-sm font-semibold", className)}
      {...props}
    />
  );
}

function DropdownMenuSeparator({ className, ...props }) {
  return (
    <Separator
      data-slot="dropdown-menu-separator"
      className={cn("-mx-1 my-1 h-px bg-border", className)}
      {...props}
    />
  );
}

export {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
};
