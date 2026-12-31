# Architecture

This document describes version 2 of QuickBite.

## Overview

The system has three parts: a React website, an Express server and a database.

## Data storage

Version 2 stores all data in MongoDB. Every order is one document that also contains its items.
The menu is cached in memory for five minutes.

## Accounts

Customers sign in with an email address and a password. The server answers with a JSON Web Token
that the browser sends with every later request.

## Images

Menu photos are stored on the server's own disk in the uploads folder, not in the database.
