import type { AnchorHTMLAttributes, MouseEvent } from "react";

import { navigate } from "../lib/router";

type Props = AnchorHTMLAttributes<HTMLAnchorElement> & { to: string; current?: boolean };

/** An anchor that navigates in-app on a plain click and behaves normally with modifier keys. */
export function Link({ to, current, onClick, children, ...rest }: Props) {
  function handle(event: MouseEvent<HTMLAnchorElement>) {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    event.preventDefault();
    navigate(to);
  }
  return (
    <a href={to} onClick={handle} aria-current={current ? "page" : undefined} {...rest}>
      {children}
    </a>
  );
}
