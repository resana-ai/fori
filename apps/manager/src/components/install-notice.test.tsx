import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MESSAGES, renderUI } from "@/test/intl";
import { InstallNotice } from "./install-notice";

describe("the not-installed banner", () => {
  it("says that Fori is paused while Resana has it uninstalled", () => {
    renderUI(<InstallNotice installed={false} />);
    expect(screen.getByRole("status")).toHaveTextContent(MESSAGES.fa.shell.notInstalledTitle);
    expect(screen.getByText(MESSAGES.fa.shell.notInstalledBody)).toBeInTheDocument();
  });

  it("is not there while Fori is installed", () => {
    renderUI(<InstallNotice installed />);
    expect(screen.queryByRole("status")).toBeNull();
  });
});
