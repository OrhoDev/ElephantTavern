/** @type {import('stylelint').Config} */
export default {
  ignoreFiles: ['**/index.css', '**/dist/**', '**/node_modules/**'],
  rules: {
    'no-duplicate-selectors': true,
  },
}
