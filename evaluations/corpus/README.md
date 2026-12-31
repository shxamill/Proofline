# QuickBite

QuickBite is a food delivery application. Customers order meals from local restaurants, and
couriers deliver them.

## Features

- Browse menus and place orders
- Pay by card through Stripe
- Track the status of an order
- Restaurant dashboard for managing menus

## Payment security

An order is only marked paid after Stripe confirms the checkout session. The browser never
decides whether an order is paid.

## Running it

Install Node.js 20, then run `npm install` and `npm start`. The server listens on port 4000.

## Status

QuickBite is a student project. It has not been reviewed by a security professional.
