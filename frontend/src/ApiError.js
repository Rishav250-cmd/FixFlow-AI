/** An error in the shape described in docs/api-contract.md, section 1. */
export class ApiError extends Error {
  constructor({ code, message, fields }) {
    super(message)
    this.code = code
    this.fields = fields ?? {}
  }
}
