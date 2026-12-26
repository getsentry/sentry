import {
  billingPackagesCsv,
  billingPackagesCsvFilename,
} from 'admin/views/billingPackages/billingPackagesCsv';
import {BillingPackagesFixture} from 'admin/views/billingPackages/fixtures/billingPackages';

function packageNamed(adminTitle: string) {
  const pkg = BillingPackagesFixture().packages.find(p => p.adminTitle === adminTitle);
  if (!pkg) {
    throw new Error(`No package ${adminTitle} in the fixture`);
  }
  return pkg;
}

function csvLines(adminTitle: string) {
  return billingPackagesCsv([packageNamed(adminTitle)]).split('\r\n');
}

describe('billingPackagesCsv', () => {
  it('writes one row per tier and interval, prices as sent', () => {
    const p =
      'b16b34b8-e5e6-4af5-8054-2b3c05944d9c,"AM3 Team, Legacy Seer",existing_customers_only';
    const errors = 'Errors,c2fa2600-1075-4855-99a2-f11e35baffde,count';
    const fixes = 'Issue Fixes,1592fe78-7a96-4ee3-b970-3927aa66361f,count';
    const scans = 'Issue Scans,bf884375-4a18-4b8a-93d4-3787fc2b0324,count';

    expect(csvLines('AM3 Team, Legacy Seer')).toEqual([
      'Package UID,Package,Availability,Line item,Line item UID,Unit,Tier kind,Interval,Volume or start,Total price (cents),Price per added unit per month (cents),Price per unit (cents)',
      `${p},,,,base,monthly,,2900,,`,
      `${p},,,,base,annual,,31200,,`,
      `${p},Seer,,cents,pool,monthly,2500,2000,,`,
      `${p},Seer,,cents,pool,annual,2500,21600,,`,
      `${p},${errors},reserved,monthly,50000,0,,`,
      `${p},${errors},reserved,annual,50000,0,,`,
      `${p},${errors},reserved,monthly,100000,1500,0.03,`,
      `${p},${errors},reserved,annual,100000,16200,,`,
      `${p},${errors},payg,monthly,50000,,,0.03625`,
      `${p},${errors},payg,annual,50000,,,0.03625`,
      `${p},${errors},payg,monthly,100000,,,0.02188`,
      `${p},${errors},payg,annual,100000,,,0.02188`,
      `${p},${fixes},payg_after_pool,monthly,0,,,100`,
      `${p},${fixes},payg_after_pool,annual,0,,,100`,
      `${p},${fixes},drawdown,monthly,0,,,100`,
      `${p},${fixes},drawdown,annual,0,,,100`,
      `${p},${scans},payg_after_pool,monthly,0,,,0.3`,
      `${p},${scans},payg_after_pool,annual,0,,,0.3`,
      `${p},${scans},payg_after_pool,monthly,10000,,,0.27`,
      `${p},${scans},payg_after_pool,annual,10000,,,0.27`,
      `${p},${scans},drawdown,monthly,0,,,0.3`,
      `${p},${scans},drawdown,annual,0,,,0.3`,
    ]);
  });

  it('writes uncapped rates and exact decimals', () => {
    const p = '211bb879-697e-497b-be56-5963706c2dcf,AM3 Team,on_sale';

    const lines = csvLines('AM3 Team');

    expect(lines).toContain(
      `${p},Seer Users,d0e1f672-f078-4dc2-b826-7619d5dadad7,count,uncapped,monthly,0,,,4000`
    );
    expect(lines).toContain(
      `${p},UI Profile Hours,b63fdc1a-0425-405a-b6e5-624b4d388478,hour,payg,annual,0,,,24.999984`
    );
  });

  it('writes rows only for the intervals a package sells', () => {
    const p = '4d63af4a-e4d3-4e71-b258-8522d7add53b,AM3 Sponsored Team,sponsored';
    const errors = 'Errors,c2fa2600-1075-4855-99a2-f11e35baffde,count';

    expect(csvLines('AM3 Sponsored Team').slice(1)).toEqual([
      `${p},,,,base,annual,,0,,`,
      `${p},${errors},reserved,annual,50000,0,,`,
      `${p},${errors},payg,annual,50000,,,0.03625`,
      `${p},${errors},payg,annual,100000,,,0.02188`,
    ]);
  });
});

describe('billingPackagesCsvFilename', () => {
  it('names the region and the time', () => {
    expect(billingPackagesCsvFilename('us', new Date('2026-12-04T17:30:00.000Z'))).toBe(
      'Billing_Packages_us_2026-12-04T17-30-00-000Z.csv'
    );
  });
});
