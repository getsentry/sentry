import type {JsonFormAdapterFieldConfig} from 'sentry/components/backendJsonFormAdapter/types';

const settingsConfigOrganization = [
  {
    name: 'role_arn',
    type: 'string',
    label: 'IAM Role ARN',
    help: 'The AWS role Seer assumes to read your infrastructure telemetry.',
    required: true,
  },
  {
    name: 'region',
    type: 'select',
    label: 'AWS MCP Region',
    help: 'The region hosting the AWS MCP server. It can query other AWS regions.',
    choices: [
      ['us-east-1', 'us-east-1'],
      ['us-west-2', 'us-west-2'],
      ['ap-southeast-1', 'ap-southeast-1'],
      ['ap-southeast-2', 'ap-southeast-2'],
      ['ap-northeast-1', 'ap-northeast-1'],
      ['eu-central-1', 'eu-central-1'],
      ['eu-west-1', 'eu-west-1'],
      ['eu-west-2', 'eu-west-2'],
    ],
    required: true,
  },
  {
    name: 'external_id',
    type: 'string',
    label: 'External ID',
    help: "Your role's trust policy must require this Sentry-generated external ID.",
    disabled: true,
    disabledReason: 'Managed by Sentry',
  },
] satisfies JsonFormAdapterFieldConfig[];

/**
 * Responses recorded from the AWS for Seer backend by driving its real pipeline,
 * verify-connection and integration-details endpoints with only AWS itself stubbed. The
 * setup-step responses (init, init_without_quick_create, step1_ok, bad_account_id) were
 * recorded from the Quick Create backend (getsentry/sentry#134991 and #135115), with and
 * without a published template. Each entry holds the request that produced the response,
 * so tests also fail if the UI stops sending what the backend accepted.
 *
 * Organization IDs are normalized to 1, the published template URL is replaced with an
 * example.com placeholder, and the signed verification receipt is replaced with a
 * placeholder; nothing else is edited. Update these when the backend contract changes:
 * tests/sentry/integrations/aws/test_integration.py asserts the same messages.
 */
export const AwsSeerResponses = {
  init_unconfigured: {
    request: {action: 'initialize', provider: 'aws'},
    status: 404,
    body: {detail: 'AWS for Seer is not configured. Contact support to enable it.'},
  },
  init: {
    request: {action: 'initialize', provider: 'aws'},
    status: 200,
    body: {
      step: 'aws_role',
      stepIndex: 0,
      totalSteps: 2,
      provider: 'aws',
      data: {
        externalId: 'sentry-org-1',
        principalArn: 'arn:aws:iam::943013980633:role/seer-aws-mcp-us',
        regions: [
          'us-east-1',
          'us-west-2',
          'ap-southeast-1',
          'ap-southeast-2',
          'ap-northeast-1',
          'eu-central-1',
          'eu-west-1',
          'eu-west-2',
        ],
        roleName: 'sentry-org-1',
        rolePath: '/sentry-seer/',
        cloudFormationTemplate: {
          AWSTemplateFormatVersion: '2010-09-09',
          Description:
            'Read infrastructure telemetry for Sentry Seer investigations (template v1). Do not change the parameters.',
          Metadata: {
            'AWS::CloudFormation::Interface': {
              ParameterLabels: {
                SentryPrincipalArn: {default: 'Sentry workload role (set by Sentry)'},
                ExternalId: {default: 'External ID (set by Sentry)'},
              },
            },
          },
          Parameters: {
            SentryPrincipalArn: {
              Type: 'String',
              Description:
                'The Sentry role that may assume this role. Copy it from Sentry.',
              AllowedPattern:
                'arn:aws:iam::943013980633:role/seer-aws-mcp-[a-z0-9-]{1,32}',
              ConstraintDescription:
                "Must be a Sentry workload role shown in Sentry's setup.",
              Default: 'arn:aws:iam::943013980633:role/seer-aws-mcp-us',
            },
            ExternalId: {
              Type: 'String',
              Description: "Your Sentry organization's external ID. Copy it from Sentry.",
              AllowedPattern: 'sentry-org-[0-9]{1,20}',
              ConstraintDescription: 'Must look like sentry-org-123.',
              Default: 'sentry-org-1',
            },
          },
          Resources: {
            SeerRole: {
              Type: 'AWS::IAM::Role',
              Properties: {
                RoleName: {Ref: 'ExternalId'},
                Path: '/sentry-seer/',
                MaxSessionDuration: 3600,
                AssumeRolePolicyDocument: {
                  Version: '2012-10-17',
                  Statement: [
                    {
                      Effect: 'Allow',
                      Principal: {AWS: {Ref: 'SentryPrincipalArn'}},
                      Action: 'sts:AssumeRole',
                      Condition: {StringEquals: {'sts:ExternalId': {Ref: 'ExternalId'}}},
                    },
                  ],
                },
                Policies: [
                  {
                    PolicyName: 'SeerTelemetry',
                    PolicyDocument: {
                      Version: '2012-10-17',
                      Statement: [
                        {
                          Effect: 'Allow',
                          Action: [
                            'cloudwatch:DescribeAlarms',
                            'cloudwatch:GetMetricData',
                            'cloudwatch:GetMetricStatistics',
                            'cloudwatch:ListMetrics',
                            'logs:DescribeLogGroups',
                            'logs:DescribeLogStreams',
                            'logs:FilterLogEvents',
                            'logs:GetLogEvents',
                            'logs:GetQueryResults',
                            'logs:StartQuery',
                            'logs:StopQuery',
                            'xray:BatchGetTraces',
                            'xray:GetServiceGraph',
                            'xray:GetTraceSummaries',
                            'ec2:DescribeInstances',
                            'ec2:DescribeInstanceStatus',
                            'ecs:DescribeClusters',
                            'ecs:DescribeServices',
                            'ecs:DescribeTasks',
                            'ecs:ListClusters',
                            'ecs:ListServices',
                            'ecs:ListTasks',
                          ],
                          Resource: '*',
                        },
                        {
                          Effect: 'Allow',
                          Action: 'signin:CreateOAuth2Token',
                          Resource:
                            'arn:aws:signin:*:*:service-principal/aws-mcp.amazonaws.com',
                        },
                      ],
                    },
                  },
                ],
              },
            },
          },
          Outputs: {
            RoleArn: {Value: {'Fn::GetAtt': ['SeerRole', 'Arn']}},
            TemplateVersion: {Value: '1'},
          },
        },
        quickCreateUrls: {
          'us-east-1':
            'https://us-east-1.console.aws.amazon.com/cloudformation/home?region=us-east-1#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'us-west-2':
            'https://us-west-2.console.aws.amazon.com/cloudformation/home?region=us-west-2#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'ap-southeast-1':
            'https://ap-southeast-1.console.aws.amazon.com/cloudformation/home?region=ap-southeast-1#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'ap-southeast-2':
            'https://ap-southeast-2.console.aws.amazon.com/cloudformation/home?region=ap-southeast-2#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'ap-northeast-1':
            'https://ap-northeast-1.console.aws.amazon.com/cloudformation/home?region=ap-northeast-1#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'eu-central-1':
            'https://eu-central-1.console.aws.amazon.com/cloudformation/home?region=eu-central-1#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'eu-west-1':
            'https://eu-west-1.console.aws.amazon.com/cloudformation/home?region=eu-west-1#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
          'eu-west-2':
            'https://eu-west-2.console.aws.amazon.com/cloudformation/home?region=eu-west-2#/stacks/create/review?templateURL=https%3A%2F%2Ftemplates.example.com%2Fseer-role-v1.json&stackName=Sentry-Seer-sentry-org-1&param_SentryPrincipalArn=arn%3Aaws%3Aiam%3A%3A943013980633%3Arole%2Fseer-aws-mcp-us&param_ExternalId=sentry-org-1',
        },
      },
    },
  },
  init_without_quick_create: {
    request: {action: 'initialize', provider: 'aws'},
    status: 200,
    body: {
      step: 'aws_role',
      stepIndex: 0,
      totalSteps: 2,
      provider: 'aws',
      data: {
        externalId: 'sentry-org-1',
        principalArn: 'arn:aws:iam::943013980633:role/seer-aws-mcp-us',
        regions: [
          'us-east-1',
          'us-west-2',
          'ap-southeast-1',
          'ap-southeast-2',
          'ap-northeast-1',
          'eu-central-1',
          'eu-west-1',
          'eu-west-2',
        ],
        roleName: 'sentry-org-1',
        rolePath: '/sentry-seer/',
        cloudFormationTemplate: {
          AWSTemplateFormatVersion: '2010-09-09',
          Description:
            'Read infrastructure telemetry for Sentry Seer investigations (template v1). Do not change the parameters.',
          Metadata: {
            'AWS::CloudFormation::Interface': {
              ParameterLabels: {
                SentryPrincipalArn: {default: 'Sentry workload role (set by Sentry)'},
                ExternalId: {default: 'External ID (set by Sentry)'},
              },
            },
          },
          Parameters: {
            SentryPrincipalArn: {
              Type: 'String',
              Description:
                'The Sentry role that may assume this role. Copy it from Sentry.',
              AllowedPattern:
                'arn:aws:iam::943013980633:role/seer-aws-mcp-[a-z0-9-]{1,32}',
              ConstraintDescription:
                "Must be a Sentry workload role shown in Sentry's setup.",
              Default: 'arn:aws:iam::943013980633:role/seer-aws-mcp-us',
            },
            ExternalId: {
              Type: 'String',
              Description: "Your Sentry organization's external ID. Copy it from Sentry.",
              AllowedPattern: 'sentry-org-[0-9]{1,20}',
              ConstraintDescription: 'Must look like sentry-org-123.',
              Default: 'sentry-org-1',
            },
          },
          Resources: {
            SeerRole: {
              Type: 'AWS::IAM::Role',
              Properties: {
                RoleName: {Ref: 'ExternalId'},
                Path: '/sentry-seer/',
                MaxSessionDuration: 3600,
                AssumeRolePolicyDocument: {
                  Version: '2012-10-17',
                  Statement: [
                    {
                      Effect: 'Allow',
                      Principal: {AWS: {Ref: 'SentryPrincipalArn'}},
                      Action: 'sts:AssumeRole',
                      Condition: {StringEquals: {'sts:ExternalId': {Ref: 'ExternalId'}}},
                    },
                  ],
                },
                Policies: [
                  {
                    PolicyName: 'SeerTelemetry',
                    PolicyDocument: {
                      Version: '2012-10-17',
                      Statement: [
                        {
                          Effect: 'Allow',
                          Action: [
                            'cloudwatch:DescribeAlarms',
                            'cloudwatch:GetMetricData',
                            'cloudwatch:GetMetricStatistics',
                            'cloudwatch:ListMetrics',
                            'logs:DescribeLogGroups',
                            'logs:DescribeLogStreams',
                            'logs:FilterLogEvents',
                            'logs:GetLogEvents',
                            'logs:GetQueryResults',
                            'logs:StartQuery',
                            'logs:StopQuery',
                            'xray:BatchGetTraces',
                            'xray:GetServiceGraph',
                            'xray:GetTraceSummaries',
                            'ec2:DescribeInstances',
                            'ec2:DescribeInstanceStatus',
                            'ecs:DescribeClusters',
                            'ecs:DescribeServices',
                            'ecs:DescribeTasks',
                            'ecs:ListClusters',
                            'ecs:ListServices',
                            'ecs:ListTasks',
                          ],
                          Resource: '*',
                        },
                        {
                          Effect: 'Allow',
                          Action: 'signin:CreateOAuth2Token',
                          Resource:
                            'arn:aws:signin:*:*:service-principal/aws-mcp.amazonaws.com',
                        },
                      ],
                    },
                  },
                ],
              },
            },
          },
          Outputs: {
            RoleArn: {Value: {'Fn::GetAtt': ['SeerRole', 'Arn']}},
            TemplateVersion: {Value: '1'},
          },
        },
        quickCreateUrls: {},
      },
    },
  },
  step1_ok: {
    request: {accountId: '123456789012', region: 'us-east-1'},
    status: 200,
    body: {
      status: 'advance',
      step: 'aws_verification',
      stepIndex: 1,
      totalSteps: 2,
      provider: 'aws',
      data: {
        roleArn: 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1',
        region: 'us-east-1',
        externalId: 'sentry-org-1',
      },
    },
  },
  bad_account_id: {
    request: {accountId: '12345', region: 'us-east-1'},
    status: 400,
    body: {accountId: ['Enter your 12-digit AWS account ID.']},
  },
  wrong_role_receipt: {
    request: {verificationReceipt: 'recorded-receipt'},
    status: 400,
    body: {
      status: 'error',
      data: {detail: 'Please verify the configured AWS role again.'},
    },
  },
  principal_changed: {
    request: {verificationReceipt: 'recorded-receipt'},
    status: 400,
    body: {
      status: 'error',
      data: {detail: 'The Sentry workload role changed. Verify the AWS role again.'},
    },
  },
  complete: {
    request: {verificationReceipt: 'recorded-receipt'},
    status: 200,
    body: {
      status: 'complete',
      data: {
        id: '7',
        name: 'AWS for Seer',
        icon: null,
        domainName: null,
        accountType: null,
        scopes: null,
        outOfDate: null,
        missingFeatures: null,
        status: 'active',
        provider: {
          key: 'aws',
          slug: 'aws',
          name: 'AWS for Seer',
          canAdd: true,
          canDisable: false,
          features: ['seer-context'],
          aspects: {},
        },
        configOrganization: [
          {
            name: 'role_arn',
            type: 'string',
            label: 'IAM Role ARN',
            help: 'The AWS role Seer assumes to read your infrastructure telemetry.',
            required: true,
          },
          {
            name: 'region',
            type: 'select',
            label: 'AWS MCP Region',
            help: 'The region hosting the AWS MCP server. It can query other AWS regions.',
            choices: [
              ['us-east-1', 'us-east-1'],
              ['us-west-2', 'us-west-2'],
              ['ap-southeast-1', 'ap-southeast-1'],
              ['ap-southeast-2', 'ap-southeast-2'],
              ['ap-northeast-1', 'ap-northeast-1'],
              ['eu-central-1', 'eu-central-1'],
              ['eu-west-1', 'eu-west-1'],
              ['eu-west-2', 'eu-west-2'],
            ],
            required: true,
          },
          {
            name: 'external_id',
            type: 'string',
            label: 'External ID',
            help: "Your role's trust policy must require this Sentry-generated external ID.",
            disabled: true,
            disabledReason: 'Managed by Sentry',
          },
        ],
        configData: {
          role_arn: 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1',
          region: 'us-east-1',
          external_id: 'sentry-org-1',
          connection_status: 'connected',
          error_detail: null,
          last_verified_at: '2026-12-11T18:34:21.938029+00:00',
        },
        externalId: '4559332467802112',
        organizationId: 4559332467802112,
        organizationIntegrationStatus: 'active',
        gracePeriodEnd: null,
      },
    },
  },
  verify_ok: {
    request: {
      roleArn: 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1',
      region: 'us-east-1',
    },
    status: 200,
    body: {
      roleArn: 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1',
      region: 'us-east-1',
      connectionStatus: 'connected',
      errorDetail: null,
      verificationReceipt: 'recorded-receipt',
    },
  },
  settings_get: {
    status: 200,
    body: {
      id: '7',
      name: 'AWS for Seer',
      icon: null,
      domainName: null,
      accountType: null,
      scopes: null,
      outOfDate: null,
      missingFeatures: null,
      status: 'active',
      provider: {
        key: 'aws',
        slug: 'aws',
        name: 'AWS for Seer',
        canAdd: true,
        canDisable: false,
        features: ['seer-context'],
        aspects: {},
      },
      configOrganization: settingsConfigOrganization,
      configData: {
        role_arn: 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1',
        region: 'us-east-1',
        external_id: 'sentry-org-1',
        connection_status: 'connected',
        error_detail: null,
        last_verified_at: '2026-12-11T18:34:21.938029+00:00',
      },
      externalId: '4559332467802112',
      organizationId: 4559332467802112,
      organizationIntegrationStatus: 'active',
      gracePeriodEnd: null,
    },
  },
};
