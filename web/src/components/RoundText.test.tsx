import { render, screen, waitFor } from "@testing-library/react";
import { RoundText } from "./RoundText";

test("shows lines between ``` as code, with their spaces, and the rest as words", () => {
  const { container } = render(<RoundText text={"Fix it.\n```js\nif (late) {\n  hurry()\n}\n```\nDone."} />);
  const code = container.querySelectorAll("code");
  expect(code).toHaveLength(1);
  expect(code[0].textContent).toBe("if (late) {\n  hurry()\n}");
  expect(screen.getByText("Fix it.")).toBeInTheDocument();
  expect(screen.getByText("Done.")).toBeInTheDocument();
  expect(container.textContent).not.toContain("```");
});

test("shows `words` as code in their sentence, without the marks", () => {
  const { container } = render(<RoundText text={"Use `===` here.\nNot = or a lone ` mark."} />);
  expect(container.querySelector("code.game-code")).toBeNull();
  expect(screen.getByText("===").tagName).toBe("CODE");
  expect(container.textContent).toBe("Use === here.\nNot = or a lone ` mark.");
});

test("shows code whose last ``` is missing", () => {
  const { container } = render(<RoundText text={"```\nrun()"} />);
  expect(container.querySelector("code")?.textContent).toBe("run()");
});

test("colors the code, whether or not its language is named", async () => {
  const { container } = render(
    <RoundText text={"```js\nreturn 1\n```\n```\ndef tip():\n    return 0\n```"} />,
  );
  await waitFor(() => expect(container.querySelectorAll(".hljs-keyword")).toHaveLength(3));
  const blocks = [...container.querySelectorAll(".game-code")].map((c) => c.textContent);
  expect(blocks).toEqual(["return 1", "def tip():\n    return 0"]);
});
