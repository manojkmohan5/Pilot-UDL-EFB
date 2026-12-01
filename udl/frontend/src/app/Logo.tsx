import logo from "../assets/udl-logo-120.png";

/** The United Document Library logo, as supplied by the client. Decorative, because the product name always sits
 * next to it. */
export function LogoMark({ className }: { className?: string }) {
  return <img className={className} src={logo} alt="" width={120} height={120} />;
}
