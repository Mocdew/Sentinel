"use client";

import { mergeProps } from "@base-ui/react/merge-props";
import { useRender } from "@base-ui/react/use-render";
import { cva, type VariantProps } from "class-variance-authority";
import type * as React from "react";
import { cn } from "@/lib/utils";
import { Spinner } from "@/components/ui/spinner";

/**
 * Pulse button recipe: pill shape, 200ms ease-out, press scale 0.98, focus ring.
 * default = primary (text colour fill, inverts per theme), accent = Pulse fill with a soft glow,
 * outline = Pulse "secondary" (translucent surface, text/25 edge), ghost, destructive = danger.
 */
export const buttonVariants = cva(
  "relative inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-full border font-medium text-body outline-none transition-[background-color,border-color,box-shadow,scale] duration-200 ease-(--ease-out) active:scale-[0.98] data-pressed:scale-[0.98] pointer-coarse:after:absolute pointer-coarse:after:size-full pointer-coarse:after:min-h-11 pointer-coarse:after:min-w-11 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-64 data-loading:select-none data-loading:text-transparent sm:text-small [&_svg:not([class*='opacity-'])]:opacity-80 [&_svg:not([class*='size-'])]:size-4 [&_svg]:pointer-events-none [&_svg]:-mx-0.5 [&_svg]:shrink-0",
  {
    defaultVariants: {
      size: "default",
      variant: "default",
    },
    variants: {
      size: {
        default: "h-10 px-4",
        icon: "size-10 sm:size-9",
        "icon-lg": "size-12 sm:size-10",
        "icon-sm": "size-8",
        "icon-xl": "size-12 [&_svg:not([class*='size-'])]:size-5",
        "icon-xs": "size-7 not-in-data-[slot=input-group]:[&_svg:not([class*='size-'])]:size-3.5",
        lg: "h-12 px-6 text-body sm:text-body",
        sm: "h-8 gap-1.5 px-3",
        xl: "h-12 px-7 text-lead sm:text-body [&_svg:not([class*='size-'])]:size-5",
        xs: "h-7 gap-1 px-2.5 text-micro sm:text-micro [&_svg:not([class*='size-'])]:size-3.5",
      },
      variant: {
        default:
          "border-transparent bg-primary text-primary-foreground shadow-sm hover:bg-primary/88 data-pressed:bg-primary/88 *:data-[slot=button-loading-indicator]:text-primary-foreground",
        accent:
          "border-transparent bg-pulse text-pulse-ink hover:bg-pulse-strong hover:shadow-[0_8px_28px_-6px_var(--glow)] data-pressed:bg-pulse-strong *:data-[slot=button-loading-indicator]:text-pulse-ink",
        destructive:
          "border-transparent bg-negative text-white hover:bg-negative/90 data-pressed:bg-negative/90 dark:text-bg *:data-[slot=button-loading-indicator]:text-white",
        "destructive-outline":
          "border-negative/40 bg-transparent text-negative hover:bg-negative-soft data-pressed:bg-negative-soft *:data-[slot=button-loading-indicator]:text-negative",
        ghost:
          "border-transparent text-text-2 hover:bg-text/6 hover:text-text data-pressed:bg-text/6 *:data-[slot=button-loading-indicator]:text-foreground",
        link: "border-transparent text-foreground underline-offset-4 hover:underline data-pressed:underline *:data-[slot=button-loading-indicator]:text-foreground",
        outline:
          "border-text/25 bg-surface/60 text-foreground shadow-(--highlight) hover:border-text/40 hover:bg-text/4 data-pressed:bg-text/6 *:data-[slot=button-loading-indicator]:text-foreground",
        secondary:
          "border-transparent bg-secondary text-secondary-foreground hover:bg-text/10 data-pressed:bg-text/10 *:data-[slot=button-loading-indicator]:text-secondary-foreground",
      },
    },
  },
);

export interface ButtonProps extends useRender.ComponentProps<"button"> {
  variant?: VariantProps<typeof buttonVariants>["variant"];
  size?: VariantProps<typeof buttonVariants>["size"];
  loading?: boolean;
}

export function Button({
  className,
  variant,
  size,
  render,
  children,
  loading = false,
  disabled: disabledProp,
  ...props
}: ButtonProps): React.ReactElement {
  const isDisabled: boolean = Boolean(loading || disabledProp);
  const typeValue: React.ButtonHTMLAttributes<HTMLButtonElement>["type"] =
    render ? undefined : "button";

  const defaultProps = {
    children: (
      <>
        {children}
        {loading && (
          <Spinner
            className="pointer-events-none absolute"
            data-slot="button-loading-indicator"
          />
        )}
      </>
    ),
    className: cn(buttonVariants({ className, size, variant })),
    "aria-disabled": loading || undefined,
    "data-loading": loading ? "" : undefined,
    "data-slot": "button",
    disabled: isDisabled,
    type: typeValue,
  };

  return useRender({
    defaultTagName: "button",
    props: mergeProps<"button">(defaultProps, props),
    render,
  });
}
