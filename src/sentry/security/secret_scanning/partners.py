from dataclasses import dataclass


@dataclass(frozen=True)
class PartnerConfig:
    """
    A secret-scanning partner that reports exposed Sentry tokens to
    `secret-scanning/<slug>/`. Each delivery is a JSON array of findings, signed
    with ECDSA P-256 over the raw body.
    """

    slug: str
    # Names the signature headers, `<prefix>-Public-Key-Identifier` and
    # `<prefix>-Public-Key-Signature`.
    header_prefix: str
    # Serves the partner's public keys as {"public_keys": [{"key_identifier", "key"}]}.
    keys_url: str

    @property
    def enabled_option(self) -> str:
        """Bool option that turns the endpoint on for this partner."""
        return f"secret-scanning.partners.{self.slug}.enabled"


PARTNERS: dict[str, PartnerConfig] = {
    config.slug: config
    for config in (
        PartnerConfig(
            slug="truffle",
            header_prefix="Truffle",
            keys_url="https://labs.trufflehog.com/partner-revocation/public_key",
        ),
    )
}
