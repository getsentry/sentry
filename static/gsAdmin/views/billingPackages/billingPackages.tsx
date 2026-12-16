import {useEffect, useState} from 'react';
import {IconDownload} from '@sentry/icons/download';
import {skipToken, useQuery} from '@tanstack/react-query';
import {parseAsString, parseAsStringLiteral, useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Tag, type TagProps} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Input} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getCells} from 'sentry/utils/cells';
import {downloadFromHref} from 'sentry/utils/downloadFromHref';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useLocation} from 'sentry/utils/useLocation';

import {PageHeader} from 'admin/components/pageHeader';
import {
  billingPackagesCsv,
  billingPackagesCsvFilename,
} from 'admin/views/billingPackages/billingPackagesCsv';
import {
  DASH,
  formatPriceCents,
  formatUnitPriceCents,
  formatVolume,
  lowestUnitPriceCents,
} from 'admin/views/billingPackages/formatters';
import type {
  Availability,
  BillingPackage,
  BillingPackagesResponse,
  IntervalKey,
  LineItem,
  RateTier,
  SharedPool,
} from 'admin/views/billingPackages/types';

const SCOPES = ['on_sale', 'all'] as const;

/** In the order the groups show. */
const AVAILABILITY: Record<
  Availability,
  {heading: string; tag: string; variant: TagProps['variant']}
> = {
  on_sale: {heading: 'For sale to new organizations', tag: 'On sale', variant: 'success'},
  on_sale_to_existing_generation: {
    heading: 'For sale to existing customers on older plans',
    tag: 'On sale to older plans',
    variant: 'info',
  },
  sponsored: {heading: 'Sponsored', tag: 'Sponsored', variant: 'promotion'},
  enterprise: {heading: 'Enterprise', tag: 'Enterprise', variant: 'muted'},
  existing_customers_only: {
    heading: 'Not for sale: existing customers only',
    tag: 'Existing customers only',
    variant: 'warning',
  },
};

const GROUP_ORDER = Object.keys(AVAILABILITY) as Availability[];

const SEER_BILLING_TAGS: Record<BillingPackage['seerBilling'], string | null> = {
  seats: 'Seer seats',
  credits: 'Seer credits',
  legacy_budget: 'Legacy Seer budget',
  none: null,
};

const BILLING_TYPES: Record<LineItem['billingType'], string> = {
  invoice_cycle: 'Invoice cycle',
  reserved_only: 'Reserved only',
  credit_only: 'Credit only',
};

const INTERVALS: Array<{key: IntervalKey; label: string; per: string}> = [
  {key: '1', label: 'Monthly', per: 'month'},
  {key: '12', label: 'Annual (paid upfront)', per: 'year'},
];

function columns(...widths: string[]): TableColumnConfig[] {
  return widths.map((width, index) => ({key: String(index), width}));
}

function groupId(availability: Availability): string {
  return `billing-packages-${availability}`;
}

function describeIncluded(item: LineItem): string {
  return item.isUnlimited || item.included === null
    ? 'Unlimited'
    : formatVolume(item.included, item.unitName);
}

function describeBillingType(item: LineItem): string {
  return [
    BILLING_TYPES[item.billingType],
    item.isOptionalAddOn ? 'optional add-on' : null,
    item.sharedPool ? `draws on the ${item.sharedPool} pool` : null,
  ]
    .filter(Boolean)
    .join(', ');
}

function describeLowestPrice(item: LineItem): string {
  const payg = lowestUnitPriceCents(item.paygTiers);
  const uncapped = lowestUnitPriceCents(item.uncappedTiers);
  const prices = [
    payg === undefined ? null : `${formatUnitPriceCents(payg)} PAYG`,
    uncapped === undefined ? null : `${formatUnitPriceCents(uncapped)} uncapped`,
  ].filter(Boolean);
  return prices.length > 0 ? prices.join(', ') : DASH;
}

function describePool(pool: SharedPool, pkg: BillingPackage): string {
  const [first, ...others] = INTERVALS.flatMap(({key, per}) => {
    const cents = pool.priceCents[key];
    return cents === undefined ? [] : [`${formatPriceCents(cents)}/${per}`];
  });
  const price = others.length > 0 ? `${first} (${others.join(', ')})` : (first ?? DASH);
  const members = pool.memberUids
    .map(uid => pkg.lineItems.find(item => item.uid === uid)?.name ?? uid)
    .join(', ');
  return `${pool.name}: ${price} buys a ${formatPriceCents(pool.budgetCents)} budget shared by ${members}`;
}

/** By monthly base price, or annual for a package sold annually only, then title. */
function byBasePriceThenTitle(a: BillingPackage, b: BillingPackage): number {
  const price = (pkg: BillingPackage) =>
    pkg.basePriceCents['1'] ?? pkg.basePriceCents['12'] ?? Infinity;
  return price(a) - price(b) || a.adminTitle.localeCompare(b.adminTitle);
}

/** "3 reserved, 3 PAYG tiers"; the noun agrees with the total. */
function describeTierCounts(item: LineItem): string {
  const counts: Array<[number, string]> = [
    [item.reservedTiers.length, 'reserved'],
    [item.paygTiers.length, 'PAYG'],
    [item.uncappedTiers.length, 'uncapped'],
    [item.drawdownTiers.length, 'drawdown'],
  ];
  const total = counts.reduce((sum, [count]) => sum + count, 0);
  const kinds = counts
    .filter(([count]) => count !== 0)
    .map(([count, kind]) => `${count} ${kind}`)
    .join(', ');
  return `${kinds} ${total === 1 ? 'tier' : 'tiers'}`;
}

function hasTiers(item: LineItem): boolean {
  return (
    item.reservedTiers.length > 0 ||
    item.paygTiers.length > 0 ||
    item.uncappedTiers.length > 0 ||
    item.drawdownTiers.length > 0
  );
}

export function BillingPackages() {
  const cells = getCells();
  const location = useLocation();
  const [region, setRegion] = useQueryState('region', parseAsString);
  const [scopeParam, setScope] = useQueryState('scope', parseAsStringLiteral(SCOPES));
  const [search, setSearch] = useState('');
  const cell = cells.find(c => c.name === region) ?? cells[0] ?? null;

  const {data, isLoading, isError, error, refetch} = useQuery(
    apiOptions.as<BillingPackagesResponse>()('/_admin/cells/$region/billing-packages/', {
      path: cell ? {region: cell.name} : skipToken,
      host: cell?.locality_url,
      staleTime: 0,
    })
  );

  // /_admin/billing-plans/#<uid> links to a package, also one that is not for sale.
  const linkedPackage = data?.packages.find(pkg => `#${pkg.uid}` === location.hash);
  const scope =
    scopeParam ??
    (linkedPackage && linkedPackage.availability !== 'on_sale' ? 'all' : 'on_sale');

  // The section only exists once the packages load, after the browser has
  // already looked for the anchor.
  useEffect(() => {
    if (linkedPackage) {
      document.getElementById(linkedPackage.uid)?.scrollIntoView();
    }
  }, [linkedPackage]);

  const query = search.trim();
  const needle = query.toLowerCase();
  const matchesSearch = (pkg: BillingPackage) =>
    pkg.adminTitle.toLowerCase().includes(needle) || pkg.uid.includes(needle);
  const inScope = (data?.packages ?? []).filter(
    pkg => scope === 'all' || pkg.availability === 'on_sale'
  );
  const packages = inScope.filter(matchesSearch);
  // Most packages are not for sale, so a search for a customer's package often
  // matches only packages the scope hides.
  const hiddenMatches =
    (data?.packages ?? []).filter(matchesSearch).length - packages.length;
  const hiddenLinkedPackage =
    linkedPackage && !packages.includes(linkedPackage) ? linkedPackage : null;
  const groups = GROUP_ORDER.map(availability => ({
    availability,
    packages: packages
      .filter(pkg => pkg.availability === availability)
      .sort(byBasePriceThenTitle),
  })).filter(group => group.packages.length > 0);

  function handleDownload() {
    if (!data || !cell) {
      return;
    }
    const csv = new Blob([billingPackagesCsv(data.packages)], {
      type: 'text/csv;charset=utf-8',
    });
    const url = URL.createObjectURL(csv);
    downloadFromHref(billingPackagesCsvFilename(cell.name, new Date()), url);
    URL.revokeObjectURL(url);
  }

  return (
    <Stack gap="xl" paddingBottom="2xl">
      <PageHeader title="Billing Packages" />
      <Text as="p" variant="muted">
        The billing-platform packages and list prices that checkout sells in a region.
        Totals are per month, or per year paid upfront. Per-unit prices are exact, except
        &ldquo;Price per added unit&rdquo;: what each step of reserved volume adds per
        unit per month, rounded to five decimal places of a cent as checkout shows it.
        &ldquo;PAYG from&rdquo; is the volume where a pay-as-you-go rate starts. For a
        line item that draws on a shared pool, such as Seer&rsquo;s, it counts the units
        used after the pool&rsquo;s budget is spent.
      </Text>

      <Flex gap="md" align="center" wrap="wrap">
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix="Region" />
          )}
          value={cell?.name ?? ''}
          options={cells.map(c => ({label: c.name, value: c.name}))}
          onChange={opt => setRegion(opt.value)}
        />
        <SegmentedControl aria-label="Packages to show" value={scope} onChange={setScope}>
          <SegmentedControl.Item key="on_sale">For sale now</SegmentedControl.Item>
          <SegmentedControl.Item key="all">All packages</SegmentedControl.Item>
        </SegmentedControl>
        <Input
          aria-label="Search packages"
          placeholder="Search by name or UID"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
        <Button icon={<IconDownload />} disabled={!data} onClick={handleDownload}>
          Download CSV
        </Button>
      </Flex>

      {!cell && (
        <Alert.Container>
          <Alert variant="warning">
            No region is available to load billing packages from.
          </Alert>
        </Alert.Container>
      )}

      {cell && data?.seerCreditsEnabled && (
        <Alert.Container>
          <Alert variant="info">
            {`Checkout in ${cell.name} bills Seer on credits: the option billing.platform.package.seer_credits.enabled is on in this region.`}
          </Alert>
        </Alert.Container>
      )}

      {isLoading && <LoadingIndicator />}

      {cell && isError && !data && (
        <LoadingError
          message={
            error instanceof RequestError && error.status === 404
              ? `${cell.name} does not serve billing packages yet. Its backend may not have this endpoint deployed.`
              : `Could not load the billing packages of ${cell.name}.`
          }
          onRetry={refetch}
        />
      )}

      {data && (
        // Every group after the first starts screens below the scope control, so
        // the count and the group links are what show that the scope changed.
        <Flex gap="md" align="center" wrap="wrap">
          <Text variant="muted">
            {scope === 'all'
              ? `Showing ${packages.length} of ${inScope.length} packages`
              : `Showing ${packages.length} of ${inScope.length} packages for sale now`}
          </Text>
          {groups.length > 1 &&
            groups.map(group => (
              <Button
                key={group.availability}
                variant="link"
                size="zero"
                onClick={() =>
                  document.getElementById(groupId(group.availability))?.scrollIntoView()
                }
              >
                {`${AVAILABILITY[group.availability].heading} (${group.packages.length})`}
              </Button>
            ))}
        </Flex>
      )}

      {hiddenLinkedPackage && (
        <Flex gap="sm" align="center" wrap="wrap">
          <Text variant="muted">
            {`The linked package ${hiddenLinkedPackage.adminTitle} is hidden by the scope or search.`}
          </Text>
          <Button
            variant="link"
            size="zero"
            onClick={() => {
              setScope('all');
              setSearch('');
            }}
          >
            Show it
          </Button>
        </Flex>
      )}

      {data &&
        (packages.length === 0 ? (
          query && hiddenMatches > 0 ? (
            <Flex gap="sm" align="center" wrap="wrap">
              <Text variant="muted">
                {`No packages for sale now match “${query}”. ${
                  hiddenMatches === 1
                    ? '1 package matches'
                    : `${hiddenMatches} packages match`
                } in all packages.`}
              </Text>
              <Button variant="link" size="zero" onClick={() => setScope('all')}>
                Show all packages
              </Button>
            </Flex>
          ) : (
            <Text as="p" variant="muted">
              {query ? `No packages match “${query}”.` : 'No packages.'}
            </Text>
          )
        ) : (
          groups.map(group => (
            <Stack key={group.availability} id={groupId(group.availability)} gap="lg">
              <Heading as="h2">{AVAILABILITY[group.availability].heading}</Heading>
              {group.packages.map(pkg => (
                <PackageSection key={pkg.uid} pkg={pkg} />
              ))}
            </Stack>
          ))
        ))}
    </Stack>
  );
}

function PackageSection({pkg}: {pkg: BillingPackage}) {
  const availability = AVAILABILITY[pkg.availability];
  const seerBilling = SEER_BILLING_TAGS[pkg.seerBilling];

  return (
    <Container
      as="section"
      id={pkg.uid}
      aria-label={pkg.adminTitle}
      borderColor="primary"
      radius="md"
      padding="lg"
    >
      <Stack gap="md">
        <Flex gap="sm" align="center" wrap="wrap">
          <Heading as="h3">{pkg.adminTitle}</Heading>
          <Tag variant={availability.variant}>{availability.tag}</Tag>
          {seerBilling && <Tag variant="muted">{seerBilling}</Tag>}
          {pkg.isEnterprise && pkg.availability !== 'enterprise' && (
            <Tag variant="muted">Enterprise</Tag>
          )}
          {pkg.vercelId && <Tag variant="muted">{`Vercel: ${pkg.vercelId}`}</Tag>}
          {pkg.isDefaultTrial && <Tag variant="info">Default trial</Tag>}
          {pkg.sponsorships.map(sponsorship => (
            <Tag key={sponsorship} variant="promotion">
              {`Sponsorship: ${sponsorship.replace(/_/g, ' ')}`}
            </Tag>
          ))}
        </Flex>
        <Flex gap="xs" align="center">
          <Text monospace size="sm" variant="muted">
            {pkg.uid}
          </Text>
          <CopyToClipboardButton
            aria-label={`Copy UID of ${pkg.adminTitle}`}
            text={pkg.uid}
            size="xs"
            variant="transparent"
          />
        </Flex>

        <SimpleTable
          aria-label="Base price"
          density="compressed"
          columns={columns('1fr', '1fr')}
          header={
            <SimpleTable.HeaderRow>
              {INTERVALS.map(interval => (
                <SimpleTable.HeaderCell key={interval.key}>
                  {interval.label}
                </SimpleTable.HeaderCell>
              ))}
            </SimpleTable.HeaderRow>
          }
        >
          <SimpleTable.Row>
            {INTERVALS.map(interval => (
              <SimpleTable.RowCell key={interval.key}>
                {formatPriceCents(pkg.basePriceCents[interval.key])}
              </SimpleTable.RowCell>
            ))}
          </SimpleTable.Row>
        </SimpleTable>

        <SimpleTable
          aria-label="Line items"
          density="compressed"
          columns={columns('2fr', '1fr', '2fr', '1fr')}
          header={
            <SimpleTable.HeaderRow>
              <SimpleTable.HeaderCell>Line item</SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>Included</SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>Billing type</SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>Lowest price per unit</SimpleTable.HeaderCell>
            </SimpleTable.HeaderRow>
          }
        >
          {pkg.lineItems.map(item => (
            <SimpleTable.Row key={item.uid}>
              <SimpleTable.RowCell>{item.name}</SimpleTable.RowCell>
              <SimpleTable.RowCell>{describeIncluded(item)}</SimpleTable.RowCell>
              <SimpleTable.RowCell>{describeBillingType(item)}</SimpleTable.RowCell>
              <SimpleTable.RowCell>{describeLowestPrice(item)}</SimpleTable.RowCell>
            </SimpleTable.Row>
          ))}
        </SimpleTable>

        {pkg.sharedPools.map(pool => (
          <Text key={pool.name}>{describePool(pool, pkg)}</Text>
        ))}

        <Stack gap="xs">
          {pkg.lineItems.filter(hasTiers).map(item => (
            <LineItemTiers key={item.uid} item={item} />
          ))}
        </Stack>
      </Stack>
    </Container>
  );
}

function LineItemTiers({item}: {item: LineItem}) {
  // Mount the tables on expand: all packages together have thousands of tiers.
  const [expanded, setExpanded] = useState(false);
  return (
    <Disclosure size="sm" expanded={expanded} onExpandedChange={setExpanded}>
      <Disclosure.Title
        trailingItems={
          <Text size="sm" variant="muted">
            {describeTierCounts(item)}
          </Text>
        }
      >
        {item.name}
      </Disclosure.Title>
      <Disclosure.Content>
        {expanded ? (
          <Stack gap="lg">
            {item.reservedTiers.length > 0 && (
              <SimpleTable
                aria-label={`${item.name} reserved tiers`}
                density="compressed"
                columns={columns('1fr', '1fr', '1fr', '1fr')}
                header={
                  <SimpleTable.HeaderRow>
                    <SimpleTable.HeaderCell>Reserved volume</SimpleTable.HeaderCell>
                    {INTERVALS.map(interval => (
                      <SimpleTable.HeaderCell key={interval.key}>
                        {interval.label}
                      </SimpleTable.HeaderCell>
                    ))}
                    <SimpleTable.HeaderCell>
                      Price per added unit (per month)
                    </SimpleTable.HeaderCell>
                  </SimpleTable.HeaderRow>
                }
              >
                {item.reservedTiers.map(tier => (
                  <SimpleTable.Row key={tier.volume}>
                    <SimpleTable.RowCell>
                      {formatVolume(tier.volume, item.unitName)}
                    </SimpleTable.RowCell>
                    {INTERVALS.map(interval => (
                      <SimpleTable.RowCell key={interval.key}>
                        {formatPriceCents(tier.priceCents[interval.key])}
                      </SimpleTable.RowCell>
                    ))}
                    <SimpleTable.RowCell>
                      {formatUnitPriceCents(tier.addedUnitPriceCents)}
                    </SimpleTable.RowCell>
                  </SimpleTable.Row>
                ))}
              </SimpleTable>
            )}
            {item.sharedPool && item.paygTiers.length > 0 && (
              <Text size="sm" variant="muted">
                {`Counted from the first unit used after the ${item.sharedPool} pool's budget is spent, not from total usage.`}
              </Text>
            )}
            <RateTiersTable
              item={item}
              kind="PAYG"
              // The pricer prices a pool member's PAYG from the first unit past the budget.
              startLabel={
                item.sharedPool
                  ? `PAYG units after the ${item.sharedPool} budget, from`
                  : 'PAYG from'
              }
              tiers={item.paygTiers}
            />
            <RateTiersTable
              item={item}
              kind="uncapped"
              startLabel="Uncapped from"
              tiers={item.uncappedTiers}
            />
            <RateTiersTable
              item={item}
              kind="drawdown"
              startLabel="Drawdown from"
              tiers={item.drawdownTiers}
            />
          </Stack>
        ) : null}
      </Disclosure.Content>
    </Disclosure>
  );
}

function RateTiersTable({
  item,
  kind,
  startLabel,
  tiers,
}: {
  item: LineItem;
  kind: string;
  startLabel: string;
  tiers: RateTier[];
}) {
  if (tiers.length === 0) {
    return null;
  }
  // One price column, unless a tier's price differs between intervals.
  const perInterval = tiers.some(
    tier => new Set(Object.values(tier.unitPriceCents)).size > 1
  );
  const priceColumns = perInterval
    ? INTERVALS.map(interval => ({
        label: `Price per unit, ${interval.label.toLowerCase()}`,
        price: (tier: RateTier) => tier.unitPriceCents[interval.key],
      }))
    : [
        {
          label: 'Price per unit',
          price: (tier: RateTier) => Object.values(tier.unitPriceCents)[0],
        },
      ];

  return (
    <SimpleTable
      aria-label={`${item.name} ${kind} tiers`}
      density="compressed"
      columns={columns('1fr', ...priceColumns.map(() => '1fr'))}
      header={
        <SimpleTable.HeaderRow>
          <SimpleTable.HeaderCell>{startLabel}</SimpleTable.HeaderCell>
          {priceColumns.map(column => (
            <SimpleTable.HeaderCell key={column.label}>
              {column.label}
            </SimpleTable.HeaderCell>
          ))}
        </SimpleTable.HeaderRow>
      }
    >
      {tiers.map(tier => (
        <SimpleTable.Row key={tier.start}>
          <SimpleTable.RowCell>
            {formatVolume(tier.start, item.unitName)}
          </SimpleTable.RowCell>
          {priceColumns.map(column => (
            <SimpleTable.RowCell key={column.label}>
              {formatUnitPriceCents(column.price(tier))}
            </SimpleTable.RowCell>
          ))}
        </SimpleTable.Row>
      ))}
    </SimpleTable>
  );
}
