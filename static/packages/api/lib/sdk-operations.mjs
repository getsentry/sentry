/** Read operation identities from generated SDK source before bundling. */
import {
  isArrowFunction,
  isCallExpression,
  isIdentifier,
  isObjectLiteralExpression,
  isPropertyAccessExpression,
  isPropertyAssignment,
  isStringLiteral,
  isTypeReferenceNode,
} from "tsrs/ast";
import { parseSource, variables } from "./generated-source.mjs";

const HTTP_METHODS = new Set(["get", "post", "put", "patch", "delete", "head", "options", "trace"]);

/** Find Options<OperationData, …>, including optional rest-tuple arguments. */
function findOptions(node, source) {
  if (isTypeReferenceNode(node) && node.typeName.getText(source) === "Options") return node;
  return node.forEachChild(child => findOptions(child, source));
}

/**
 * Extract exported function names, data types, HTTP methods and canonical paths.
 * Fail on unsupported generator output instead of publishing incomplete metadata.
 * @param {string} text Contents of sdk.gen.ts.
 * @returns {{functionName:string, dataType:string, method:string, path:string, optional:boolean}[]}
 */
export function parseSdkOperations(text) {
  const source = parseSource("sdk.gen.ts", text);
  const operations = [];
  const routes = new Set();
  for (const declaration of variables(source, { exported: true })) {
    const fn = declaration.initializer;
    if (!isIdentifier(declaration.name) || !fn || !isArrowFunction(fn)) {
      throw new Error(`Unsupported SDK operation: ${declaration.name.getText(source)}`);
    }
    const [parameter] = fn.parameters;
    const options = parameter?.type && findOptions(parameter.type, source);
    const dataType = options?.typeArguments?.[0];
    const call = isCallExpression(fn.body) && fn.body;
    const callee = call && call.expression;
    const request = call && call.arguments[0];
    const url = request && isObjectLiteralExpression(request) && request.properties.find(property =>
      isPropertyAssignment(property) &&
      (isStringLiteral(property.name) ? property.name.text : property.name.getText(source)) === "url");
    if (!dataType || !isTypeReferenceNode(dataType) || !isIdentifier(dataType.typeName) ||
        !callee || !isPropertyAccessExpression(callee) || !HTTP_METHODS.has(callee.name.text) ||
        !url || !isStringLiteral(url.initializer)) {
      throw new Error(`Unsupported SDK operation: ${declaration.name.text}`);
    }
    const method = callee.name.text.toUpperCase();
    const path = url.initializer.text;
    const key = `${method} ${path}`;
    if (routes.has(key)) throw new Error(`Multiple SDK operations for ${key}`);
    routes.add(key);
    operations.push({
      functionName: declaration.name.text,
      dataType: dataType.typeName.text,
      method,
      path,
      // constrain-throw-options.mjs turns `options?` into a rest tuple.
      optional: !!(parameter.questionToken ?? parameter.dotDotDotToken),
    });
  }
  if (operations.length === 0) throw new Error("No SDK operations found");
  return operations;
}
